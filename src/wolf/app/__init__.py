import sys
from dataclasses import dataclass, field
from traceback import format_exception

import svcs
import structlog
from wolf.pipeline import Wrapper, chain_wrap
from wolf.resolvers import URIResolver, Params, Extra
from wolf.app.errors import DEFAULTS, ErrorHandlers, Handler
from wolf.app.nodes import Mapping, Node
from wolf.app.response import Response
from wolf.app.request import Request
from wolf.wsgi.types import WSGIEnviron, WSGICallable, ExceptionInfo
from wolf.utils import immutable_cached_property
from wolf.app.pluggability import Installable
from wolf.app.events import Events


logger = structlog.get_logger("wolf.app")

# In the environ, the request that failed: `handle_error` gives it to the
# handler. It is only there after an error.
FAILED_REQUEST = "wolf.failed_request"


# An application is only equal to itself, and can be the key of a dict.
@dataclass(kw_only=True, repr=False, eq=False)
class Application(Node):
    resolver: URIResolver
    request_cls: type[Request] = Request
    events: Events = field(default_factory=Events)
    services: svcs.Registry = field(default_factory=svcs.Registry)
    middlewares: tuple[Wrapper, ...] = field(default_factory=tuple)
    sinks: Mapping = field(default_factory=Mapping)
    errors: ErrorHandlers = field(default_factory=ErrorHandlers)

    def __post_init__(self):
        self.services.register_value(Application, self)
        self.services.register_value(URIResolver, self.resolver)
        self.services.register_factory(Params, Params)
        self.services.register_factory(Extra, Extra)

    def handle_exception(self, exc_info: ExceptionInfo, environ: WSGIEnviron):
        """Override from the Node class to handle errors as 500 responses.

        The client is not told about the error: its message could contain a
        path, a query or some personal data.

        A handler of `Exception`, or of 500, replaces this response, but not a
        None.
        """
        # No traceback here. Showing it may read the local variables, and the
        # services they depend on are closed: see `respond`.
        logger.critical(exc_info[1], exc_info=False)
        self.events.lifecycle.on_error.send(self, exc_info=exc_info)
        return self.request_cls.response_cls.error(500)

    def find_handler(self, error: Exception) -> Handler | None:
        """What answers to an expected error. The others have no handler here.

        All those of the application come before the ones of wolf.
        """
        return self.errors.find(error) or DEFAULTS.find(error)

    def handle_error(
            self,
            error: Exception,
            environ: WSGIEnviron
    ) -> WSGICallable | None:
        """Override from the Node class to use the handlers in `errors`.

        If a handler fails, no other one is tried: the answer is a 500 that
        depends on nothing.
        """
        request = environ.pop(FAILED_REQUEST, None)
        handler = self.find_handler(error)
        if handler is None:
            answer = self.handle_exception(sys.exc_info(), environ)
            handler = self.errors.unexpected
            if answer is None or handler is None:
                return answer
        try:
            # Without a request, the error comes from what precedes it.
            return handler(request or self.request_cls(environ), error)
        except Exception as err:
            # As a text: the services that the handler had are closed.
            logger.critical(
                "An error handler failed.",
                exception="".join(format_exception(err)).rstrip())
            self.events.lifecycle.on_error.send(self, exc_info=sys.exc_info())
            # That of wolf: the one of the application may be what fails.
            return Response.error(500)

    def use(self, *components: Installable):
        logger.info(f"Installing new components on {self}.")
        for component in components:
            logger.info(f"Installing {component}.")
            component.install(self)

    @immutable_cached_property
    def endpoint(self):
        return chain_wrap(
            self.middlewares,
            self.resolver.resolve
        )

    def resolve(self, environ: WSGIEnviron) -> WSGICallable:
        if self.sinks:
            sink = self.sinks.find(environ)
            if sink is not None:
                return sink

        request = self.request_cls(environ)
        try:
            self.events.lifecycle.on_request.send(self, request=request)
            with request.bind(self.services):
                return self.respond(request)
        except Exception:
            environ[FAILED_REQUEST] = request
            raise

    def respond(self, request: Request) -> WSGICallable:
        """Call the view and the middlewares, while the services are open."""
        try:
            response = self.endpoint(request)
            self.events.lifecycle.on_response.send(self, response=response)
            return response
        except Exception as err:
            if self.find_handler(err) is None:
                # While the services are still open.
                logger.critical(err, exc_info=True)
            else:
                # An expected answer: a traceback would take much longer than
                # the request itself.
                logger.debug(
                    repr(err),
                    method=request.environ.get("REQUEST_METHOD"),
                    path=request.environ.get("PATH_INFO"))
            raise

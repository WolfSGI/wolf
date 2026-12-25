from dataclasses import dataclass, field

import svcs
import structlog
from kettu.exceptions import HTTPError, ParsingException
from wolf.pipeline import Wrapper, chain_wrap
from wolf.abc.resolvers import URIResolver, Params, Extra
from wolf.app.nodes import Mapping, Node, error_response
from wolf.app.response import Response
from wolf.app.request import Request
from wolf.wsgi.types import WSGIEnviron, WSGICallable, ExceptionInfo
from wolf.utils import immutable_cached_property
from wolf.app.pluggability import Installable
from wolf.app.events import Events


logger = structlog.get_logger("wolf.app")
Response  # Exposed.


# An application is only equal to itself, and can be the key of a dict.
@dataclass(kw_only=True, repr=False, eq=False)
class Application(Node):
    resolver: URIResolver
    request_cls: type[Request] = Request
    events: Events = field(default_factory=Events)
    services: svcs.Registry = field(default_factory=svcs.Registry)
    middlewares: tuple[Wrapper, ...] = field(default_factory=tuple)
    sinks: Mapping = field(default_factory=Mapping)

    def __post_init__(self):
        self.services.register_value(Application, self)
        self.services.register_value(URIResolver, self.resolver)
        self.services.register_factory(Params, Params)
        self.services.register_factory(Extra, Extra)

    def handle_exception(self, exc_info: ExceptionInfo, environ: WSGIEnviron):
        """Override from the Node class to handle errors as 500 responses.

        The client is not told about the error: its message could contain a
        path, a query or some personal data.
        """
        # No traceback here. Showing it may read the local variables, and the
        # services they depend on are closed: see `resolve`.
        logger.critical(exc_info[1], exc_info=False)
        self.events.lifecycle.on_error.send(self, exc_info=exc_info)
        return error_response(500)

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
        self.events.lifecycle.on_request.send(self, request=request)
        with request.open(self.services):
            try:
                response = self.endpoint(request)
                self.events.lifecycle.on_response.send(
                    self, response=response)
                return response
            except (HTTPError, ParsingException) as err:
                # An expected answer: a traceback would take much longer than
                # the request itself.
                logger.debug(
                    repr(err),
                    method=environ.get("REQUEST_METHOD"),
                    path=environ.get("PATH_INFO"))
                raise
            except Exception as err:
                # While the services are still open.
                logger.critical(err, exc_info=True)
                raise

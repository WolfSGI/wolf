import svcs
import typing as t
import urllib.parse
from contextlib import contextmanager
from svcs.exceptions import ServiceNotFoundError
from autorouting import MatchedRoute
from kettu.datastructures import Data
from kettu.exceptions import HTTPError
from kettu.headers import ContentType, Cookies, Query, parse_wsgi_path
from kettu.request import RequestHeaders
from wolf.utils import immutable_cached_property
from wolf.abc.request import RequestProtocol
from wolf.resolvers import URIResolver
from wolf.app.container import RequestContainer
from wolf.app.parsers import BodyParser, parser
from wolf.app.response import Response
from wolf.wsgi.types import WSGIEnviron


T = t.TypeVar("T")

NONE_PROVIDED = object()


class Headers(RequestHeaders):
    """The headers of a WSGI request, each one parsed when it is first read."""

    __slots__ = ("environ",)

    def __init__(self, environ: WSGIEnviron):
        super().__init__()
        self.environ = environ

    def get_raw(self, name: str) -> str | None:
        key = name.upper().replace("-", "_")
        if key not in ("CONTENT_TYPE", "CONTENT_LENGTH"):
            key = f"HTTP_{key}"
        return self.environ.get(key)

    def get(self, name: str, default: t.Any = None) -> str | t.Any:
        """Any header, as it was received. An empty one is a missing one."""
        return self.get_raw(name) or default


class Request(RequestProtocol[WSGIEnviron]):

    """What a client asks, and the services to answer it.

    An application can have its own, given as its `request_cls`::

        class UploadRequest(Request):
            response_cls = MyResponse
            body_parser = BodyParser(parser, max_size=200 * 1024 * 1024)
    """

    response_cls: type[Response] = Response
    body_parser: BodyParser = parser

    services: svcs.Container | None
    route: MatchedRoute | None

    def __init__(self, environ: WSGIEnviron):
        self.environ = environ
        self.services = None
        self.route = None  # Set by the resolver.

    @contextmanager
    def bind(self, registry: svcs.Registry) -> t.Iterator['Request']:
        """Give this request its own services, and close them at the end."""
        for service, factory in REQUEST_SERVICES.items():
            if service not in registry:
                registry.register_factory(service, factory)

        try:
            with RequestContainer(registry) as services:
                services.request = self
                self.services = services
                yield self
        finally:
            # Its services are closed, even after an error.
            self.services = None

    def get(self, cls: type[T], *, default: t.Any = NONE_PROVIDED) -> t.Any:
        if self.services is None:
            raise RuntimeError(
                "The services are only available while the request is bound "
                "to a registry.")
        try:
            return self.services.get(cls)
        except ServiceNotFoundError:
            if default is NONE_PROVIDED:
                raise
            return default

    @immutable_cached_property
    def headers(self) -> Headers:
        return Headers(self.environ)

    # An empty variable is the same as a missing one: see the PEP 3333.

    @property
    def method(self) -> str:
        return self.environ.get("REQUEST_METHOD") or "GET"

    @property
    def scheme(self) -> str:
        return self.environ.get("wsgi.url_scheme") or "http"

    @property
    def querystring(self) -> str:
        return self.environ.get("QUERY_STRING") or ""

    @property
    def remote_addr(self) -> str:
        return self.environ.get("REMOTE_ADDR") or "127.0.0.1"

    @property
    def body(self) -> t.BinaryIO:
        return self.environ["wsgi.input"]

    @immutable_cached_property
    def path(self) -> str:
        return parse_wsgi_path(self.environ.get("PATH_INFO") or "/")

    @immutable_cached_property
    def root_path(self) -> str:
        return urllib.parse.quote(self.environ.get("SCRIPT_NAME") or "")

    @immutable_cached_property
    def host(self) -> tuple[str, int | None]:
        """Where the request was sent, even without a `Host` header."""
        if self.headers.host is not None:
            return self.headers.host
        port = self.environ.get("SERVER_PORT")
        return self.environ["SERVER_NAME"], int(port) if port else None

    @property
    def domain(self) -> str:
        return self.host[0]

    @property
    def cookies(self) -> Cookies | None:
        return self.headers.cookies

    @property
    def content_type(self) -> ContentType | None:
        return self.headers.content_type

    @property
    def body_length(self) -> int | None:
        """How many bytes can be read, or None: up to the end of the body.

        Without a length, some servers never tell the end. Those that do have
        this variable, which is not in the PEP 3333 but widely used.
        """
        terminated = self.environ.get("wsgi.input_terminated", False)
        if self.headers.get("Transfer-Encoding"):
            # It prevails over the length, and only a server can decode it.
            if not terminated:
                raise HTTPError(411)
            return None
        length = self.headers.content_length
        if length is None and not terminated:
            return 0
        return length

    @immutable_cached_property
    def data(self) -> Data:
        if self.content_type is None:
            return Data()
        return self.body_parser.parse(
            self.body, self.content_type, self.body_length)

    def url_for(self, /, *args, **kwargs) -> str:
        """The whole URL of a view: see the `path_for` of the resolver."""
        path = self.get(URIResolver).path_for(*args, **kwargs)
        if path is None:
            raise LookupError(f"No URL found for {args!r}.")
        return f"{self.application_uri}{path}"


def get_current_request(svcs_container: svcs.Container) -> Request:
    request = getattr(svcs_container, "request", None)
    if request is None:
        # This container was not created by a request.
        raise ServiceNotFoundError(Request)
    return request


def get_matched_route(svcs_container: svcs.Container) -> MatchedRoute:
    route = svcs_container.get(Request).route
    if route is None:
        # The request has not been resolved yet.
        raise ServiceNotFoundError(MatchedRoute)
    return route


# What can be obtained from any request, with `request.get`. These factories
# are registered once in a registry. What they return belongs to the container
# of each request, which gives them the current one.
REQUEST_SERVICES = {
    Request: get_current_request,
    Cookies: lambda svcs_container: svcs_container.get(Request).cookies,
    Query: lambda svcs_container: svcs_container.get(Request).query,
    Data: lambda svcs_container: svcs_container.get(Request).data,
    MatchedRoute: get_matched_route,
}

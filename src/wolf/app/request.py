import svcs
import typing as t
import urllib.parse
from contextlib import contextmanager
from datetime import datetime
from svcs.exceptions import ServiceNotFoundError
from autorouting import MatchedRoute
from kettu.datastructures import Data
from kettu.exceptions import HTTPError, ParsingException
from kettu import headers
from wolf.utils import immutable_cached_property
from wolf.abc.request import RequestProtocol
from wolf.app.container import RequestContainer
from wolf.app.parsers import parser
from wolf.app.response import Response, FileWrapperResponse
from wolf.wsgi.types import WSGIEnviron


T = t.TypeVar("T")

NONE_PROVIDED = object()
ACCEPT_ALL = headers.Accept([])
ALL_LANGUAGES = headers.Languages([])
ALL_ETAGS = headers.ETags([])

UNSET = object()


def parse_content_length(value: str) -> int:
    if not (value.isascii() and value.isdigit()):
        raise ParsingException("Content length is malformed.")
    return int(value)


def header_property(
        name: str,
        *,
        caster=None,
        default=UNSET,
        on_missing: int = 400
):
    """Create a read-only cached header property.
    """
    def getter(request: RequestProtocol):
        value = request.environ.get(name, "")
        if value == "":
            # The same as a missing one: see the PEP 3333.
            if default is UNSET:
                raise HTTPError(on_missing)
            return default
        return value if caster is None else caster(value)

    return immutable_cached_property(getter)


class Request(RequestProtocol[WSGIEnviron]):

    __slots__ = ('environ', 'context', 'response_cls', 'route')

    context: svcs.Container | None
    response_cls: type[Response] | type[FileWrapperResponse]
    route: MatchedRoute | None

    def __init__(
            self,
            environ: WSGIEnviron,
            response_cls: type[Response] | type[FileWrapperResponse] = Response
    ):
        self.context = None
        self.route = None  # Set by the resolver.
        self.environ = environ
        self.response_cls = response_cls

    @contextmanager
    def __call__(self, registry: svcs.Registry) -> 'Request':
        for service, factory in REQUEST_SERVICES.items():
            if service not in registry:
                registry.register_factory(service, factory)

        try:
            with RequestContainer(registry) as context:
                context.request = self
                self.context = context
                yield self
        finally:
            # Its services are closed, even after an error.
            self.context = None

    def get(self, t: type[T], *, default=NONE_PROVIDED):
        if self.context is None:
            raise NotImplementedError('Context is unavailable.')
        try:
            return self.context.get(t)
        except ServiceNotFoundError:
            if default is NONE_PROVIDED:
                raise
            return default

    path: str = header_property(
        "PATH_INFO",
        caster=headers.parse_wsgi_path,
        default="/"
    )

    root_path: str = header_property(
        "SCRIPT_NAME",
        default="",
        caster=urllib.parse.quote
    )

    cookies: headers.Cookies | None = header_property(
        "HTTP_COOKIE",
        caster=headers.Cookies.from_string,
        default=None
    )

    scheme: str = header_property(
        "wsgi.url_scheme",
        default="http"
    )

    querystring: str = header_property(
        "QUERY_STRING",
        default=""
    )

    content_type: headers.ContentType | None = header_property(
        "CONTENT_TYPE",
        caster=headers.ContentType.from_string,
        default=None
    )

    content_length: int | None = header_property(
        "CONTENT_LENGTH",
        caster=parse_content_length,
        default=None
    )

    method: str = header_property(
        "REQUEST_METHOD",
        default="GET"
    )

    body: t.BinaryIO = header_property(
        "wsgi.input"
    )

    remote_addr: str = header_property(
        "REMOTE_ADDR",
        default="127.0.0.1"
    )

    accept: headers.Accept = header_property(
        "HTTP_ACCEPT",
        caster=headers.Accept.from_string,
        default=ACCEPT_ALL
    )

    authorization: headers.Authorization = header_property(
        "HTTP_AUTHORIZATION",
        caster=headers.Authorization.from_string,
        default=None
    )

    accept_language: headers.Languages = header_property(
        "HTTP_ACCEPT_LANGUAGE",
        caster=headers.Languages.from_string,
        default=ALL_LANGUAGES
    )

    range: headers.Ranges | None = header_property(
        "HTTP_RANGE",
        caster=headers.Ranges.from_string,
        default=None
    )

    if_match: headers.ETags = header_property(
        "HTTP_IF_MATCH",
        caster=headers.ETags.from_string,
        default=ALL_ETAGS
    )

    if_none_match: headers.ETags = header_property(
        "HTTP_IF_NONE_MATCH",
        caster=headers.ETags.from_string,
        default=ALL_ETAGS
    )

    if_modified_since: datetime | None = header_property(
        "HTTP_IF_MODIFIED_SINCE",
        caster=headers.parse_http_datetime,
        default=None
    )

    if_unmodified_since: datetime | None = header_property(
        "HTTP_IF_UNMODIFIED_SINCE",
        caster=headers.parse_http_datetime,
        default=None
    )

    @immutable_cached_property
    def if_range(self) -> headers.ETag | datetime | None:
        try:
            value = self.environ["HTTP_IF_RANGE"]
            if '"' in value:
                return headers.ETag.from_string(value)
            return headers.parse_http_datetime(value)
        except KeyError:
            return None

    @immutable_cached_property
    def host(self) -> tuple[str, int]:
        try:
            domain, port = headers.parse_host(self.environ["HTTP_HOST"])
        except KeyError:
            domain = self.environ["SERVER_NAME"]
            port = self.environ.get("SERVER_PORT")
            if port:
                port = int(port)
            else:
                port = 80 if self.scheme == "http" else 443
        return domain, port

    @immutable_cached_property
    def domain(self) -> str:
        domain, _ = self.host
        return domain

    @immutable_cached_property
    def data(self) -> Data:
        if self.content_type:
            return parser.parse(
                self.environ["wsgi.input"],
                self.content_type
            )
        return Data()


def get_current_request(svcs_container: svcs.Container) -> Request:
    request = getattr(svcs_container, "request", None)
    if request is None:
        # This container was not opened by a request.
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
    headers.Cookies: lambda svcs_container: (
        svcs_container.get(Request).cookies),
    headers.Query: lambda svcs_container: svcs_container.get(Request).query,
    Data: lambda svcs_container: svcs_container.get(Request).data,
    MatchedRoute: get_matched_route,
}

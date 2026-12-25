import svcs
import urllib.parse
from typing import Any, BinaryIO, Generic, TypeVar, overload
from autorouting import MatchedRoute
from authsources.protocols import RequestProtocol as BaseRequestProtocol
from abc import ABC, abstractmethod
from collections.abc import Mapping
from kettu.datastructures import Data
from kettu.headers import Query, Cookies, ContentType
from kettu.request import RequestHeaders
from wolf.abc.response import ResponseProtocol
from wolf.utils import immutable_cached_property


E = TypeVar("E", bound=Mapping)
T = TypeVar('T')
D = TypeVar('D')

# Those of the RFC 3986, but the single quote: an URI ends up in a page.
QUERY_CHARACTERS = "%/?:@!$&()*+,;="


class RequestProtocol(ABC, BaseRequestProtocol, Generic[E]):
    environ: E
    response_cls: type[ResponseProtocol]
    # None if the request is not bound to a registry.
    services: svcs.Container | None
    # None until the resolver finds it.
    route: MatchedRoute | None

    @overload
    def get(self, cls: type[T]) -> T: ...

    @overload
    def get(self, cls: type[T], *, default: D) -> T | D: ...

    @abstractmethod
    def get(self, cls: type[T], *, default: Any = ...) -> Any:
        """A service. Without a default, a missing one is an error."""

    @abstractmethod
    def url_for(self, /, *args: Any, **kwargs: Any) -> str: ...

    @property
    @abstractmethod
    def headers(self) -> RequestHeaders: ...

    @property
    @abstractmethod
    def body(self) -> BinaryIO: ...

    @property
    @abstractmethod
    def data(self) -> Data: ...

    @property
    @abstractmethod
    def remote_addr(self) -> str: ...

    @property
    @abstractmethod
    def method(self) -> str: ...

    @property
    @abstractmethod
    def domain(self) -> str: ...

    @property
    @abstractmethod
    def root_path(self) -> str: ...

    @property
    @abstractmethod
    def path(self) -> str: ...

    @property
    @abstractmethod
    def querystring(self) -> str | bytes: ...

    @property
    @abstractmethod
    def cookies(self) -> Cookies | None: ...

    @property
    @abstractmethod
    def content_type(self) -> ContentType | None: ...

    @property
    @abstractmethod
    def host(self) -> tuple[str, int | None]: ...

    @property
    @abstractmethod
    def scheme(self) -> str: ...

    @immutable_cached_property
    def query(self) -> Query:
        return Query.from_string(self.querystring)

    @immutable_cached_property
    def application_uri(self) -> str:
        scheme = self.scheme
        server, port = self.host
        default_port = 443 if scheme == "https" else 80
        if not port or port == default_port:
            return f"{scheme}://{server}{self.root_path}"
        return f"{scheme}://{server}:{port}{self.root_path}"

    def uri(self, include_query: bool = True) -> str:
        uri = f"{self.application_uri}{urllib.parse.quote(self.path)}"
        if include_query and (query := self.querystring):
            if isinstance(query, str):
                # Each character is a byte: see the PEP 3333.
                query = query.encode("latin-1")
            # The client already encoded it, unlike the path. This only encodes
            # what is not allowed in an URI.
            return f"{uri}?{urllib.parse.quote(query, safe=QUERY_CHARACTERS)}"
        return uri

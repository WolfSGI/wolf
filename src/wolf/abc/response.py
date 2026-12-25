import orjson
from typing import Any, Generic, TypeVar
from collections.abc import Mapping, Iterable, Iterator, Callable
from http import HTTPStatus
from collections import deque
from kettu.headers import ContentType, Cookies
from kettu.response import ResponseHeaders
from kettu.constants import EMPTY_STATUSES, REDIRECT_STATUSES
from kettu.types import HTTPCode


BodyT = str | bytes | Iterator[bytes]
HeadersT = Mapping[str, str] | Iterable[tuple[str, str]]
F = TypeVar("F", bound=Callable)


HTML = ContentType("text/html", {"charset": "utf-8"})
JSON = ContentType("application/json", {})


class ResponseProtocol(Generic[F]):
    __slots__ = ("status", "body", "headers", "_finishers")

    status: HTTPStatus
    headers: ResponseHeaders
    body: BodyT | None
    _finishers: deque[F] | None

    def __init__(
        self,
        status: HTTPCode = 200,
        body: BodyT | None = None,
        headers: HeadersT | None = None,
    ):
        self.status = HTTPStatus(status)
        self.body = body
        # A copy: those that are given may be shared.
        self.headers = ResponseHeaders()
        if headers is not None:
            self.headers.update(ResponseHeaders(headers))
        self._finishers = None

    def add_finisher(self, task: F):
        if self._finishers is None:
            self._finishers = deque([task])
        else:
            self._finishers.append(task)

    @property
    def cookies(self) -> Cookies:
        return self.headers.cookies

    def get_content(self) -> bytes | None:
        """The whole body, or None if it is a stream."""
        if self.body is None or self.status in EMPTY_STATUSES:
            return b""
        if isinstance(self.body, bytes):
            return self.body
        if isinstance(self.body, str):
            return self.body.encode()
        if isinstance(self.body, Iterator):
            return None
        raise TypeError(f"Body of type {type(self.body)!r} is not supported.")

    def __iter__(self) -> Iterator[bytes]:
        content = self.get_content()
        if content is None:
            yield from self.body
        elif content:
            yield content

    # The type of the content is only a default: the headers can have another.

    @classmethod
    def json(
            cls,
            data: Any,
            status: HTTPCode = 200,
            headers: HeadersT | None = None,
    ) -> "ResponseProtocol":
        response = cls(status, orjson.dumps(data), headers)
        if "Content-Type" not in response.headers:
            response.headers.content_type = JSON
        return response

    @classmethod
    def html(
            cls,
            body: str | bytes,
            status: HTTPCode = 200,
            headers: HeadersT | None = None,
    ) -> "ResponseProtocol":
        response = cls(status, body, headers)
        if "Content-Type" not in response.headers:
            response.headers.content_type = HTML
        return response

    @classmethod
    def redirect(
            cls,
            location: str,
            status: HTTPCode = 303,
            headers: HeadersT | None = None,
    ) -> "ResponseProtocol":
        if status not in REDIRECT_STATUSES:
            raise ValueError(f"{status}: unknown redirection code.")
        response = cls(status, None, headers)
        response.headers.location = location
        return response

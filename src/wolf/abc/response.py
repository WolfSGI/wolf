import orjson
from io import BytesIO
from pathlib import Path
from typing import Generic, TypeVar, AnyStr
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


UNSET = object()

HTML = ContentType("text/html", {"charset": "utf-8"})


class FileResponseProtocol:

    __slots__ = ("status", "block_size", "headers", "file_")

    def __init__(
            self,
            file_: Path | BytesIO,
            status: HTTPCode = 200,
            block_size: int = 4096,
            headers: HeadersT | None = None,
    ):
        self.status = HTTPStatus(status)
        self.file_ = file_
        self.headers = ResponseHeaders(headers)  # idempotent.
        self.block_size = block_size

    @property
    def cookies(self) -> Cookies:
        return self.headers.cookies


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
        self.headers = ResponseHeaders(headers)  # idempotent.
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
        if self.status in EMPTY_STATUSES:
            return b""
        if self.body is None:
            return self.status.description.encode()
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

    @classmethod
    def to_json(
            cls,
            code: HTTPCode = 200,
            body: BodyT | None = None,
            headers: HeadersT | None = None,
    ) -> "ResponseProtocol":
        data = orjson.dumps(body)
        if headers is None:
            headers = {"Content-Type": "application/json"}
        else:
            headers = ResponseHeaders(headers)
            headers["Content-Type"] = "application/json"
        return cls(code, data, headers)

    @classmethod
    def html(
            cls,
            code: HTTPCode = 200,
            body: AnyStr = b"",
            headers: HeadersT | None = None,
    ) -> "ResponseProtocol":
        response = cls(code, body, headers=headers)
        response.headers.content_type = HTML
        return response

    @classmethod
    def redirect(
            cls,
            location: str | None,
            code: HTTPCode = 303,
            body: BodyT | None = None,
            headers: HeadersT | None = None,
    ) -> "ResponseProtocol":
        if code not in REDIRECT_STATUSES:
            raise ValueError(f"{code}: unknown redirection code.")

        response = cls(code, body, headers=headers)
        if location is not None:
            response.headers.location = location
        return response

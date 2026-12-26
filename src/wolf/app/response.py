import orjson
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping
from http import HTTPStatus
from io import SEEK_CUR, BytesIO
from pathlib import Path
from typing import Any, BinaryIO
from wsgiref.util import FileWrapper
from kettu.constants import EMPTY_STATUSES, REDIRECT_STATUSES
from kettu.exceptions import (
    HTTPError, ParsingException, RangeNotSatisfiable)
from kettu.headers import ContentType, Cookies
from kettu.request import RequestHeaders
from kettu.response import ResponseHeaders
from kettu.types import HTTPCode
from wolf.abc.response import ResponseProtocol
from wolf.app.headers import Headers
from wolf.wsgi.types import WSGIEnviron, WSGICallable, StartResponse, Finisher


BodyT = str | bytes | Iterator[bytes]
HeadersT = Mapping[str, str] | Iterable[tuple[str, str]]


HTML = ContentType("text/html", {"charset": "utf-8"})
JSON = ContentType("application/json", {})
TEXT = ContentType("text/plain", {"charset": "utf-8"})


class ClosingBody:
    """What is sent of a response, that still has to be closed."""

    def __init__(self, blocks: Iterable[bytes], close: Callable[[], None]):
        self.blocks = blocks
        self.close = close

    def __iter__(self) -> Iterator[bytes]:
        return iter(self.blocks)


class Response(WSGICallable, ResponseProtocol):
    """What a view returns when it has answered.

    A view that refuses to answer raises a `HTTPError` instead, whatever the
    depth: the application turns it into a response, and the services that
    were about to save data or send something are told about the failure.

    The views of an application can use this class directly. A reusable
    package should prefer `request.response_cls`: the application may have
    its own.
    """

    status: HTTPStatus
    headers: ResponseHeaders
    body: BodyT | None
    _finishers: deque[Finisher] | None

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

    def add_finisher(self, task: Finisher):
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
    # The status is given by name, as it comes first in `Response`.

    @classmethod
    def json(
            cls,
            data: Any,
            *,
            status: HTTPCode = 200,
            headers: HeadersT | None = None,
    ) -> "Response":
        response = cls(status, orjson.dumps(data), headers)
        if "Content-Type" not in response.headers:
            response.headers.content_type = JSON
        return response

    @classmethod
    def html(
            cls,
            body: str | bytes,
            *,
            status: HTTPCode = 200,
            headers: HeadersT | None = None,
    ) -> "Response":
        response = cls(status, body, headers)
        if "Content-Type" not in response.headers:
            response.headers.content_type = HTML
        return response

    @classmethod
    def redirect(
            cls,
            location: str,
            *,
            status: HTTPCode = 303,
            headers: HeadersT | None = None,
    ) -> "Response":
        if status not in REDIRECT_STATUSES:
            raise ValueError(f"{status}: unknown redirection code.")
        response = cls(status, headers=headers)
        response.headers.location = location
        return response

    @classmethod
    def error(
            cls,
            status: HTTPCode,
            body: str | bytes | None = None,
            *,
            headers: HeadersT | None = None,
    ) -> "Response":
        """Describe an error, in plain text. Without a body, the status is.

        An application uses the one of its `response_cls` for all its errors:
        override it to give them another format.
        """
        if body is None:
            body = HTTPStatus(status).description
        response = cls(status, body, headers)
        if (
            response.status not in EMPTY_STATUSES
            and "Content-Type" not in response.headers
        ):
            response.headers.content_type = TEXT
        return response

    @classmethod
    def from_httperror(cls, error: HTTPError) -> "Response":
        return cls.error(error.status, error.body, headers=error.headers)

    def close(self):
        """Close the body, then exhaust the list of finishers.

        No error is handled here. An exception will cause the closing operation
        to fail during iteration.
        """
        # A stream may not be finished, if the client left.
        if hasattr(self.body, "close"):
            self.body.close()
        while self._finishers:
            finisher = self._finishers.popleft()
            finisher(self)

    def __call__(
        self, environ: WSGIEnviron, start_response: StartResponse
    ) -> Iterable[bytes]:
        is_head = environ.get("REQUEST_METHOD") == "HEAD"
        status = f"{self.status.value} {self.status.phrase}"
        headers = list(self.headers.items())
        content = self.get_content()
        if (
            content is not None
            and self.status not in EMPTY_STATUSES
            and "Content-Length" not in self.headers
            # A view for HEAD may not know the body that GET would have.
            and not (is_head and self.body is None)
        ):
            # Without it, a server may have to close the connection.
            headers.append(("content-length", str(len(content))))
        start_response(status, headers)

        if is_head:
            return ClosingBody((), self.close)
        if content is None:
            return self
        return ClosingBody((content,) if content else (), self.close)


def read_part(
        file: BinaryIO, offset: int, length: int, block_size: int
) -> Iterator[bytes]:
    """Some bytes of a file, counted from its current position."""
    file.seek(offset, SEEK_CUR)
    while length and (block := file.read(min(block_size, length))):
        length -= len(block)
        yield block


class FileWrapperResponse(Response):
    """A file, that the server may send by itself.

    A client can ask for a part of it, to resume a download or to move in a
    video. The `Accept-Ranges` header decides: by default, it is `bytes` for a
    `Path`. A `BytesIO` doesn't have it, as it is often made for each request:
    the parts of two different contents would be put together.
    """

    body: Path | BytesIO
    # The offset and the length of what is sent, or None for the whole file.
    part: tuple[int, int] | None

    def __init__(
            self,
            body: Path | BytesIO,
            status: HTTPCode = 200,
            headers: HeadersT | None = None,
            *,
            block_size: int = 65536
    ):
        super().__init__(status, body, headers)
        self.block_size = block_size
        self.part = None
        if isinstance(body, Path):
            self.headers.setdefault("Accept-Ranges", "bytes")

    def get_size(self) -> int:
        """The size of the whole file."""
        if isinstance(self.body, Path):
            return self.body.stat().st_size
        if isinstance(self.body, BytesIO):
            return self.body.getbuffer().nbytes - self.body.tell()
        raise TypeError("Response file should be a Path or a BytesIO object.")

    def select_part(self, asked: RequestHeaders, method: str) -> None:
        """Become a 206 or a 416, if the client asks for a part of the file.

        This is done when the response is sent: its headers are complete. The
        whole file is always a valid answer (RFC 9110 § 14.2). It is the one
        for a malformed `Range`, or for several parts that don't touch.
        """
        if (
            method != "GET"
            or self.status != HTTPStatus.OK
            or self.headers.get("Accept-Ranges") != "bytes"
        ):
            return
        try:
            ranges = asked.range
        except ParsingException:
            return
        if ranges is None or ranges.unit != "bytes":
            return

        # The version that the client has a part of. It sends back the ETag or
        # the date as it received them; a weak ETag is not precise enough.
        version = asked.get_raw("If-Range")
        if version and (version.startswith("W/") or version not in (
                self.headers.get("ETag"), self.headers.get("Last-Modified"))):
            return

        size = self.get_size()
        if not size:
            # Some clients always ask for a part: this is not their mistake.
            return
        try:
            parts = ranges.resolve(size, merge=True).values
        except RangeNotSatisfiable:
            self.status = HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE
            self.part = (0, 0)
            self.headers.content_range = f"bytes */{size}"
            # A cache must not keep it for those who want the whole file.
            self.headers.cache_control = "no-store"
        else:
            if len(parts) > 1:
                return
            first, last = parts[0]
            self.status = HTTPStatus.PARTIAL_CONTENT
            self.part = (first, last - first + 1)
            self.headers.content_range = f"bytes {first}-{last}/{size}"
        self.headers.content_length = self.part[1]

    def __call__(
        self, environ: WSGIEnviron, start_response: StartResponse
    ) -> Iterable[bytes]:
        method = environ.get("REQUEST_METHOD") or "GET"
        if "HTTP_RANGE" in environ:
            self.select_part(Headers(environ), method)
        # The file comes first: if it is missing, the server can still answer
        # something else.
        headers = list(self.headers.items())
        is_empty = self.status in EMPTY_STATUSES
        if not is_empty and "Content-Length" not in self.headers:
            headers.append(("content-length", str(self.get_size())))
        blocks = None
        if not is_empty and method != "HEAD":
            file = self.body
            if isinstance(file, Path):
                file = file.open("rb")
            if self.part is None:
                # The one of the server is optional.
                file_wrapper = environ.get('wsgi.file_wrapper', FileWrapper)
                blocks = file_wrapper(file, self.block_size)
            else:
                # Not the wrapper: a server may send the file up to its end.
                blocks = ClosingBody(
                    read_part(file, *self.part, self.block_size), file.close)

        start_response(f"{self.status.value} {self.status.phrase}", headers)
        if blocks is None:
            return ClosingBody((), self.close)
        if not self._finishers:
            # As it is: the server recognizes its own wrapper.
            return blocks

        def close():
            try:
                if hasattr(blocks, "close"):
                    blocks.close()
            finally:
                self.close()

        return ClosingBody(blocks, close)

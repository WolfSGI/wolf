import orjson
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping
from http import HTTPStatus
from io import BytesIO
from pathlib import Path
from typing import Any
from wsgiref.util import FileWrapper
from kettu.constants import EMPTY_STATUSES, REDIRECT_STATUSES
from kettu.exceptions import HTTPError
from kettu.headers import ContentType, Cookies
from kettu.response import ResponseHeaders
from kettu.types import HTTPCode
from wolf.abc.response import ResponseProtocol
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


class FileWrapperResponse(Response):
    """A file, that the server may send by itself."""

    body: Path | BytesIO

    def __init__(
            self,
            body: Path | BytesIO,
            status: HTTPCode = 200,
            headers: HeadersT | None = None,
            *,
            block_size: int = 4096
    ):
        super().__init__(status, body, headers)
        self.block_size = block_size

    def get_size(self) -> int:
        if isinstance(self.body, Path):
            return self.body.stat().st_size
        if isinstance(self.body, BytesIO):
            return self.body.getbuffer().nbytes - self.body.tell()
        raise TypeError("Response file should be a Path or a BytesIO object.")

    def __call__(
        self, environ: WSGIEnviron, start_response: StartResponse
    ) -> Iterable[bytes]:
        # The file comes first: if it is missing, the server can still answer
        # something else.
        headers = list(self.headers.items())
        is_empty = self.status in EMPTY_STATUSES
        if not is_empty and "Content-Length" not in self.headers:
            headers.append(("content-length", str(self.get_size())))
        blocks = None
        if not is_empty and environ.get("REQUEST_METHOD") != "HEAD":
            file = self.body
            if isinstance(file, Path):
                file = file.open("rb")
            # The one of the server is optional.
            file_wrapper = environ.get('wsgi.file_wrapper', FileWrapper)
            blocks = file_wrapper(file, self.block_size)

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

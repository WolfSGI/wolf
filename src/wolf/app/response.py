from io import BytesIO
from pathlib import Path
from collections.abc import Callable, Iterable, Iterator
from wsgiref.util import FileWrapper
from kettu.constants import EMPTY_STATUSES
from kettu.types import HeadersT, HTTPCode
from wolf.abc.response import ResponseProtocol
from wolf.wsgi.types import WSGIEnviron, WSGICallable, StartResponse, Finisher


class ClosingBody:
    """What is sent of a response, that still has to be closed."""

    def __init__(self, blocks: Iterable[bytes], close: Callable[[], None]):
        self.blocks = blocks
        self.close = close

    def __iter__(self) -> Iterator[bytes]:
        return iter(self.blocks)


class Response(WSGICallable, ResponseProtocol[Finisher]):
    """What a view returns when it has answered.

    A view that refuses to answer raises a `HTTPError` instead, whatever the
    depth: the application turns it into a response, and the services that
    were about to save something are told about the failure.

    The views of an application can use this class directly. A reusable
    package should prefer `request.response_cls`: the application may have
    its own.
    """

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

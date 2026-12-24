from io import BytesIO
from pathlib import Path
from collections.abc import Callable, Iterable, Iterator
from wsgiref.util import FileWrapper
from kettu.constants import EMPTY_STATUSES
from wolf.abc.response import ResponseProtocol, FileResponseProtocol
from wolf.wsgi.types import WSGIEnviron, WSGICallable, StartResponse, Finisher


class ClosingBody:
    """What is sent of a response, that still has to be closed."""

    def __init__(self, blocks: Iterable[bytes], close: Callable[[], None]):
        self.blocks = blocks
        self.close = close

    def __iter__(self) -> Iterator[bytes]:
        return iter(self.blocks)


class Response(WSGICallable, ResponseProtocol[Finisher]):

    def close(self):
        """Exhaust the list of finishers. No error is handled here.
        An exception will cause the closing operation to fail during iteration.
        """
        if self._finishers:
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


class FileWrapperResponse(WSGICallable, FileResponseProtocol):

    def __call__(self, environ: WSGIEnviron, start_response: StartResponse):
        status = f"{self.status.value} {self.status.phrase}"
        start_response(status, list(self.headers.items()))
        if environ.get("REQUEST_METHOD") == "HEAD":
            return ()

        if isinstance(self.file_, Path):
            filelike = self.file_.open("rb")
        elif isinstance(self.file_, BytesIO):
            filelike = self.file_
        else:
            raise TypeError(
                "Response file should be a Path or a BytesIO object.")

        # The one of the server is optional.
        file_wrapper = environ.get('wsgi.file_wrapper', FileWrapper)
        return file_wrapper(filelike, self.block_size)

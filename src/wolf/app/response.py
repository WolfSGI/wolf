from io import BytesIO
from pathlib import Path
from typing import Iterable
from wsgiref.util import FileWrapper
from wolf.abc.response import ResponseProtocol, FileResponseProtocol
from wolf.wsgi.types import WSGIEnviron, WSGICallable, StartResponse, Finisher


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
        status = f"{self.status.value} {self.status.phrase}"
        start_response(status, list(self.headers.items()))
        return self


class FileWrapperResponse(WSGICallable, FileResponseProtocol):

    def __call__(self, environ: WSGIEnviron, start_response: StartResponse):
        status = f"{self.status.value} {self.status.phrase}"
        start_response(status, list(self.headers.items()))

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

import sys
from http import HTTPStatus
from pathlib import PurePosixPath
from abc import ABC, abstractmethod
from collections import UserDict
from kettu.constants import EMPTY_STATUSES
from kettu.exceptions import ContentTooLarge, HTTPError, ParsingException
from kettu.response import ResponseHeaders
from kettu.types import HeadersT, HTTPCode
from wolf.app.response import Response
from wolf.wsgi.types import (
    WSGICallable, WSGIEnviron, StartResponse, ExceptionInfo
)


# In the environ, the headers to add to an error that becomes a response. A
# middleware can't do it: a service can fail after it, while it is closed.
ERROR_HEADERS = "wolf.error_headers"


def error_response(
        status: HTTPCode,
        body: str | bytes | None = None,
        headers: HeadersT | None = None
) -> Response:
    """What a node answers after an error. The others raise a `HTTPError`.

    The body is a plain text, unless the headers tell otherwise.

    Without a body, the error is described.
    """
    if body is None:
        body = HTTPStatus(status).description
    # A copy: those of an exception may be shared.
    response = Response(status, body, ResponseHeaders(headers).copy())
    if (
        response.status not in EMPTY_STATUSES
        and "Content-Type" not in response.headers
    ):
        response.headers.content_type = "text/plain; charset=utf-8"
    return response


class Node(ABC, WSGICallable):

    @abstractmethod
    def resolve(self, environ: WSGIEnviron) -> WSGICallable:
        pass

    def handle_exception(
            self,
            exc_info: ExceptionInfo,
            environ: WSGIEnviron
    ) -> WSGICallable | None:
        """This method handles exceptions happening while the
        application is trying to render/process/interpret the request.
        """
        pass

    def __call__(self, environ: WSGIEnviron, start_response: StartResponse):
        wsgicallable = None
        try:
            wsgicallable = self.resolve(environ)
        except HTTPError as exc:
            wsgicallable = error_response(exc.status, exc.body, exc.headers)
        except ContentTooLarge as exc:
            wsgicallable = error_response(413, str(exc))
        except ParsingException as exc:
            # The request is malformed: this is not an error of the server.
            wsgicallable = error_response(400, str(exc))
        except Exception:
            wsgicallable = self.handle_exception(sys.exc_info(), environ)
            if wsgicallable is None:
                raise
        else:
            return wsgicallable(environ, start_response)

        headers = getattr(wsgicallable, "headers", None)
        if headers is not None:
            for name, value in environ.get(ERROR_HEADERS, ()):
                headers.setdefault(name, value)
        return wsgicallable(environ, start_response)


class Mapping(Node, UserDict[str, WSGICallable]):
    def __setitem__(self, path: str, script: WSGICallable):
        super().__setitem__(str("/" / PurePosixPath(path)), script)

    def find(self, environ: WSGIEnviron) -> WSGICallable | None:
        """The script of a path, if any. The environ is adapted to it."""
        # The server can omit the empty variables: see the PEP 3333.
        uri = PurePosixPath(environ.get("PATH_INFO") or "/")
        for current in (uri, *uri.parents):
            if (script := self.get(str(current))) is not None:
                if current.parents:
                    environ["SCRIPT_NAME"] = (
                        environ.get("SCRIPT_NAME", "") + str(current))
                if current != uri:
                    environ["PATH_INFO"] = f"/{uri.relative_to(current)}"
                else:
                    environ["PATH_INFO"] = "/"
                return script
        return None

    def resolve(self, environ: WSGIEnviron) -> WSGICallable:
        script = self.find(environ)
        if script is None:
            raise HTTPError(404)
        return script

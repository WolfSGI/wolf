import sys
import structlog
from http import HTTPStatus
from pathlib import PurePosixPath
from abc import ABC, abstractmethod
from collections import UserDict
from html_resources.store import normalize
from kettu.constants import EMPTY_STATUSES
from kettu.exceptions import ContentTooLarge, HTTPError, ParsingException
from kettu.headers import ContentType
from kettu.types import HeadersT, HTTPCode
from wolf.app.response import Response
from wolf.wsgi.types import (
    WSGICallable, WSGIEnviron, StartResponse, ExceptionInfo
)


logger = structlog.get_logger("wolf.app.nodes")


# In the environ, the headers to add to an error that becomes a response. A
# middleware can't do it: a service can fail after it, while it is closed.
ERROR_HEADERS = "wolf.error_headers"

TEXT = ContentType("text/plain", {"charset": "utf-8"})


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
    response = Response(status, body, headers)
    if (
        response.status not in EMPTY_STATUSES
        and "Content-Type" not in response.headers
    ):
        response.headers.content_type = TEXT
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
        """Log an unexpected error, and answer with a 500.

        The client is not told about the error. Override it to answer
        something else, or to return None: the error is then raised again, for
        the node or the server that called this one.
        """
        logger.critical(exc_info[1], exc_info=exc_info)
        return error_response(500)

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
    """Some scripts by path. "admin", "/admin" and "/admin/" are the same."""

    @staticmethod
    def normalize(path: str | PurePosixPath) -> str:
        return str("/" / PurePosixPath(path))

    def __setitem__(self, path: str, script: WSGICallable):
        super().__setitem__(self.normalize(path), script)

    def __getitem__(self, path: str) -> WSGICallable:
        return super().__getitem__(self.normalize(path))

    def __delitem__(self, path: str):
        super().__delitem__(self.normalize(path))

    def __contains__(self, path: str) -> bool:
        return super().__contains__(self.normalize(path))

    def find(self, environ: WSGIEnviron) -> WSGICallable | None:
        """The script of a path, if any. The environ is adapted to it."""
        # The server can omit the empty variables: see the PEP 3333.
        path = normalize(environ.get("PATH_INFO") or "/")
        current = path
        while (script := self.data.get(current)) is None:
            if current == "/":
                return None
            current = current.rpartition("/")[0] or "/"
        if current != "/":
            environ["SCRIPT_NAME"] = environ.get("SCRIPT_NAME", "") + current
            path = path.removeprefix(current) or "/"
        environ["PATH_INFO"] = path
        return script

    def resolve(self, environ: WSGIEnviron) -> WSGICallable:
        script = self.find(environ)
        if script is None:
            raise HTTPError(404)
        return script

"""What an application answers after an error.

By default, the errors are described by the `error` method of the response, in
plain text. An application has its own answers, by type of error or by status::

    @app.errors.register(IntegrityError)
    def conflict(request, error):
        return Response.error(409, "It already exists.")

    @app.errors.register(404)
    def not_found(request, error):
        return Response.html(NOT_FOUND, status=404)

They are called once the services of the request are closed: the SQL session
is already rolled back. This is why they are also given the errors of the
services that fail while closing, such as a refused SQL commit.
"""
from collections.abc import Callable
from kettu.exceptions import ContentTooLarge, HTTPError, ParsingException
from kettu.types import HTTPCode
from signature_registries import TypedValue
from wolf.app.request import Request
from wolf.app.response import Response
from wolf.wsgi.types import WSGICallable


Handler = Callable[[Request, Exception], WSGICallable]


# The status of the expected errors that don't have their own.
STATUSES = {ParsingException: 400, ContentTooLarge: 413}


class ErrorHandlers(TypedValue[Exception, Handler]):
    """Some handlers, by type of error or by status.

    A status is for all the errors that lead to it: 400 has the `HTTPError` of
    this status, and the `ParsingException`.

    `common | mine` has the handlers of both: `mine` comes first.
    """

    def register(self, error: type[Exception] | HTTPCode):
        def add(handler: Handler) -> Handler:
            self[error] = handler
            return handler
        return add

    def find(self, error: Exception) -> Handler | None:
        """The handler of the closest type, from the error to its parents.

        The status comes just before `HTTPError`, which has them all, and just
        after the other types that lead to it. An error that only `Exception`
        has is not found: see `unexpected`.
        """
        status = None
        for error_type in type(error).__mro__:
            if error_type is Exception:
                break
            if error_type is HTTPError and error.status in self:
                return self[error.status]
            if error_type in self:
                return self[error_type]
            if status is None and error_type in STATUSES:
                # Only the closest one: a 413 is not a 400.
                status = STATUSES[error_type]
                if status in self:
                    return self[status]
        return None

    @property
    def unexpected(self) -> Handler | None:
        """What answers to the errors that nobody expected."""
        return self.get(500) or self.get(Exception)


# The expected errors of any node. The handlers of an application prevail.
DEFAULTS = ErrorHandlers()


@DEFAULTS.register(HTTPError)
def http_error(request: Request, error: HTTPError) -> Response:
    return request.response_cls.from_httperror(error)


@DEFAULTS.register(ParsingException)
def malformed(request: Request, error: ParsingException) -> Response:
    # The request is malformed: this is not an error of the server.
    return request.response_cls.error(400, str(error))


@DEFAULTS.register(ContentTooLarge)
def too_large(request: Request, error: ContentTooLarge) -> Response:
    return request.response_cls.error(413, str(error))

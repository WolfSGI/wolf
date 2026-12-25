import structlog
from functools import wraps
from dataclasses import dataclass
from kettu.cors import CORSPolicy
from kettu.exceptions import HTTPError
from kettu.response import ResponseHeaders
from wolf.abc.request import RequestProtocol
from wolf.abc.response import ResponseProtocol
from wolf.app.nodes import ERROR_HEADERS


logger = structlog.get_logger("wolf.app.middlewares.cors")


@dataclass(kw_only=True)
class CORS:
    """Let the scripts of another site read the responses, errors included.

    It should be the first middleware: the errors of those before it, when
    they don't call it, have no such headers.
    """
    policy: CORSPolicy

    def set_missing_headers(self, headers: ResponseHeaders):
        """Without them, the browser hides the response from the script."""
        for name, value in self.policy.headers():
            headers.setdefault(name, value)

    def __call__(self, handler):
        @wraps(handler)
        def cors_middleware(
                request: RequestProtocol, *args, **kwargs
        ) -> ResponseProtocol:
            if request.method != "OPTIONS":
                # For the errors that the application turns into responses.
                request.environ[ERROR_HEADERS] = tuple(self.policy.headers())
                try:
                    response = handler(request, *args, **kwargs)
                except HTTPError as exc:
                    # Another middleware may answer in its place.
                    exc.headers = ResponseHeaders(exc.headers).copy()
                    self.set_missing_headers(exc.headers)
                    raise
                self.set_missing_headers(response.headers)
                return response

            # We intercept the preflight.
            # If a route was possible registered for OPTIONS,
            # this will override it.
            logger.debug("Cors policy crafting preflight response.")
            origin = request.environ.get("HTTP_ORIGIN")
            acr_method = request.environ.get(
                "HTTP_ACCESS_CONTROL_REQUEST_METHOD")
            acr_headers = request.environ.get(
                "HTTP_ACCESS_CONTROL_REQUEST_HEADERS")
            return request.response_cls(
                200,
                headers=list(
                    self.policy.preflight(
                        origin=origin,
                        acr_method=acr_method,
                        acr_headers=acr_headers
                    )
                ),
            )

        return cors_middleware

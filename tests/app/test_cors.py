import pytest
from contextlib import contextmanager
from http import HTTPStatus
from unittest.mock import Mock
from kettu.cors import CORSPolicy
from kettu.exceptions import ContentTooLarge, HTTPError, ParsingException
from webtest.app import TestRequest as EnvironBuilder
from wolf.app import Application
from wolf.app.middlewares import CORS
from wolf.app.response import Response


ORIGIN = "https://a.example"


def call(policy, view=None, method="GET", **headers):
    """Give the status and the headers, for a request of another site."""
    app = Application(
        resolver=Mock(resolve=view or (lambda request: Response(200))),
        middlewares=(CORS(policy=policy),))
    start_response = Mock()
    environ = EnvironBuilder.blank(
        "/", method=method, headers={"Origin": ORIGIN, **headers}).environ
    b"".join(app(environ, start_response))
    status, headers = start_response.call_args.args
    headers = dict(headers)
    headers.pop("content-length", None)
    return status, headers


def test_cors_preflight():
    view = Mock()
    assert call(CORSPolicy(), view, "OPTIONS", **{
        "Access-Control-Request-Method": "PUT",
        "Access-Control-Request-Headers": "X-In",
    }) == ("200 OK", {
        "access-control-allow-origin": "*",
        "access-control-allow-methods": "PUT",
        "access-control-allow-headers": "X-In",
    })
    view.assert_not_called()


def test_cors_preflight_explicit_origin():
    status, headers = call(
        CORSPolicy(origin=ORIGIN, methods=["GET"]), method="OPTIONS")
    assert headers == {
        "access-control-allow-origin": ORIGIN,
        "access-control-allow-methods": "GET",
        "vary": "Origin",
    }


def test_cors_response():
    policy = CORSPolicy(
        origin=ORIGIN, credentials=True, expose_headers=["X-Out"])
    assert call(policy) == ("200 OK", {
        "access-control-allow-origin": ORIGIN,
        "access-control-allow-credentials": "true",
        "access-control-expose-headers": "X-Out",
    })


def test_cors_response_headers_of_the_view():
    def view(request):
        return Response(200, headers={
            "Access-Control-Allow-Origin": "https://b.example"})

    status, headers = call(CORSPolicy(), view)
    assert headers == {"access-control-allow-origin": "https://b.example"}


@pytest.mark.parametrize("own_headers", (
    None,
    {"WWW-Authenticate": "Basic"},
    [("WWW-Authenticate", "Basic")],
))
def test_cors_http_error(own_headers):
    view = Mock(side_effect=HTTPError(401, headers=own_headers))
    status, headers = call(CORSPolicy(origin=ORIGIN), view)
    assert status == "401 Unauthorized"
    assert headers == {
        **({"www-authenticate": "Basic"} if own_headers else {}),
        "access-control-allow-origin": ORIGIN,
        "content-type": "text/plain;charset=utf-8",
    }


def test_cors_http_error_headers_of_the_view():
    view = Mock(side_effect=HTTPError(403, headers={
        "Access-Control-Allow-Origin": "https://b.example"}))
    status, headers = call(CORSPolicy(), view)
    assert headers["access-control-allow-origin"] == "https://b.example"


SECRET = "postgres://admin:secret@db"


def call_app(app, method="GET"):
    start_response = Mock()
    environ = EnvironBuilder.blank(
        "/", method=method, headers={"Origin": ORIGIN}).environ
    body = b"".join(app(environ, start_response))
    status, headers = start_response.call_args.args
    return int(status.split()[0]), dict(headers), body


@pytest.mark.parametrize("policy", (
    CORSPolicy(),
    CORSPolicy(origin=ORIGIN, credentials=True, expose_headers=["X-Out"]),
    # Another site: the browser refuses this origin.
    CORSPolicy(origin="https://b.example"),
))
@pytest.mark.parametrize("error, status, message", (
    (ParsingException("Malformed."), 400, b"Malformed."),
    (ContentTooLarge("Too large."), 413, b"Too large."),
    (RuntimeError(SECRET), 500,
     HTTPStatus.INTERNAL_SERVER_ERROR.description.encode()),
))
def test_cors_other_errors(policy, error, status, message):
    """They have the headers of any other response, and the same body."""
    def answer(**view):
        return call_app(Application(
            resolver=Mock(resolve=Mock(**view)),
            middlewares=(CORS(policy=policy),)))

    _, expected, _ = answer(return_value=Response(200))
    expected.pop("content-length", None)
    found, headers, body = answer(side_effect=error)
    assert (found, body) == (status, message)
    assert headers == {
        **expected,
        "content-type": "text/plain;charset=utf-8",
        "content-length": str(len(message)),
    }


def test_cors_service_failing_at_closing():
    """This error comes after the middleware has answered."""
    @contextmanager
    def service():
        yield 1
        raise RuntimeError(SECRET)

    def view(request):
        request.get(int)
        return Response(200, "Saved.", headers={"X-View": "1"})

    app = Application(
        resolver=Mock(resolve=view),
        middlewares=(CORS(policy=CORSPolicy(origin=ORIGIN)),))
    app.services.register_factory(int, service)
    status, headers, body = call_app(app)
    assert status == 500
    assert headers["access-control-allow-origin"] == ORIGIN
    assert "x-view" not in headers
    assert SECRET.encode() not in body


def test_cors_error_response_of_the_application():
    """It can be any WSGI application, with its own headers or none."""
    class Custom(Application):
        answer = None

        def handle_exception(self, exc_info, environ):
            return self.answer

    def bare(environ, start_response):
        start_response("503 Service Unavailable", [])
        return ()

    app = Custom(
        resolver=Mock(resolve=Mock(side_effect=RuntimeError)),
        middlewares=(CORS(policy=CORSPolicy()),))
    app.answer = bare
    assert call_app(app) == (503, {}, b"")
    app.answer = Response(503, headers={
        "Access-Control-Allow-Origin": "https://b.example"})
    status, headers, _ = call_app(app)
    assert headers["access-control-allow-origin"] == "https://b.example"


def test_errors_without_cors():
    app = Application(resolver=Mock(resolve=Mock(side_effect=RuntimeError)))
    status, headers, _ = call_app(app)
    assert status == 500
    assert not any(name.startswith("access-control") for name in headers)

import pytest
from unittest.mock import Mock
from kettu.cors import CORSPolicy
from kettu.exceptions import HTTPError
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

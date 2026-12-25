import pytest
from unittest.mock import Mock
from webtest.app import TestRequest as EnvironBuilder
from wolf.app import Application
from wolf.app.nodes import Mapping
from wolf.app.request import Request
from wolf.app.response import Response
from wolf.wsgi.hosts import TrustedHosts
from wolf.wsgi.proxy import ProxyMiddleware


TRUSTED = ("example.com", ".example.org", "[::1]")


def show_uri(environ, start_response):
    response = Response(200, Request(environ).application_uri)
    return response(environ, start_response)


def create_app(app=show_uri):
    return TrustedHosts(app, hosts=TRUSTED)


def call(app, path="/", **variables):
    environ = EnvironBuilder.blank(path).environ
    environ.update(variables)
    start_response = Mock()
    body = b"".join(app(environ, start_response))
    return int(start_response.call_args.args[0].split()[0]), body.decode()


REFUSED = (400, "Host is not trusted.")


@pytest.mark.parametrize("host", (
    "example.com",
    "example.com:8080",
    "Example.COM",
    "example.com.",
    "example.com.:8080",
    "example.org",
    "www.example.org",
    "a.b.example.org:8080",
    "[::1]",
    "[::1]:8080",
))
def test_trusted(host):
    status, _ = call(create_app(), HTTP_HOST=host)
    assert status == 200


@pytest.mark.parametrize("host", (
    "evil.com",
    # Only a name with a leading dot has subdomains.
    "www.example.com",
    "example.com.evil.com",
    "evilexample.com",
    "evilexample.org",
    "example.org.evil.com",
    "example.com..",
    ".",
    "[::2]",
    "127.0.0.1",
))
def test_not_trusted(host):
    assert call(create_app(), HTTP_HOST=host) == REFUSED


@pytest.mark.parametrize("host", (
    "example.com@evil.com",
    "example.com, evil.com",
    "example.com/evil.com",
    "example.com:port",
    "[::1].evil.com",
))
def test_malformed(host):
    status, _ = call(create_app(), HTTP_HOST=host)
    assert status == 400


@pytest.mark.parametrize("host", ({}, {"HTTP_HOST": ""}))
def test_without_host_header(host):
    """The name of the server is used in the URLs: it is the one checked."""
    app = create_app()

    def call_server(name):
        environ = EnvironBuilder.blank("/").environ
        del environ["HTTP_HOST"]
        environ.update(host, SERVER_NAME=name)
        start_response = Mock()
        b"".join(app(environ, start_response))
        return start_response.call_args.args[0]

    assert call_server("Example.com") == "200 OK"
    assert call_server("backend") == "400 Bad Request"


def test_application():
    """Nothing of it is called for another host, its sinks included."""
    view = Mock(return_value=Response(200, "view"))
    middleware = Mock(side_effect=lambda handler: handler)
    sink = Mock(side_effect=Response(200, "sink"))
    on_request = Mock()
    application = Application(
        resolver=Mock(resolve=view), middlewares=(middleware,))
    application.sinks["/static"] = sink
    application.events.lifecycle.on_request.connect(on_request)
    app = create_app(application)

    assert call(app, HTTP_HOST="evil.com") == REFUSED
    assert call(app, "/static/a.js", HTTP_HOST="evil.com") == REFUSED
    for unused in (view, middleware, sink, on_request):
        unused.assert_not_called()

    assert call(app, HTTP_HOST="example.com") == (200, "view")
    assert call(app, "/static/a.js", HTTP_HOST="example.com") == (200, "sink")


def test_mapping():
    app = create_app(Mapping({"/one": show_uri, "/two": show_uri}))
    assert call(app, "/one", HTTP_HOST="evil.com") == REFUSED
    assert call(app, "/two", HTTP_HOST="evil.com") == REFUSED
    assert call(app, "/two", HTTP_HOST="example.com") == (
        200, "http://example.com/two")


def test_errors_of_the_application_are_left_to_it():
    app = create_app(Mock(side_effect=RuntimeError("An error.")))
    with pytest.raises(RuntimeError):
        call(app, HTTP_HOST="example.com")


def test_forwarded_host():
    """`ProxyMiddleware` is outside: the host that it sets is checked."""
    app = ProxyMiddleware(create_app())
    assert call(
        app, HTTP_HOST="backend",
        HTTP_X_FORWARDED_HOST="example.com") == (200, "http://example.com")
    assert call(
        app, HTTP_HOST="example.com",
        HTTP_X_FORWARDED_HOST="evil.com") == REFUSED


def test_forwarded_host_is_not_read_without_proxy():
    assert call(
        create_app(), HTTP_HOST="evil.com",
        HTTP_X_FORWARDED_HOST="example.com") == REFUSED

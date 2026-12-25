import pytest
from operator import attrgetter
from kettu.exceptions import HTTPError, ParsingException
from kettu.headers import ETag, ETags
from svcs import Registry
from wolf.app.request import Request


@pytest.mark.parametrize("name, attribute, expected", (
    ("CONTENT_LENGTH", "headers.content_length", None),
    ("CONTENT_TYPE", "content_type", None),
    ("HTTP_COOKIE", "cookies", None),
    ("HTTP_RANGE", "headers.range", None),
    ("PATH_INFO", "path", "/"),
))
def test_missing_or_empty_variable(name, attribute, expected):
    """A server can omit an empty variable: both mean the same."""
    assert attrgetter(attribute)(Request({})) == expected
    assert attrgetter(attribute)(Request({name: ""})) == expected


def test_missing_mandatory_variable():
    # A mistake of the server, not of the client.
    with pytest.raises(KeyError):
        Request({}).body


def test_content_length():
    assert Request({"CONTENT_LENGTH": "12"}).headers.content_length == 12
    for value in ("abc", "-1", "1_000", "²"):
        with pytest.raises(ParsingException):
            Request({"CONTENT_LENGTH": value}).headers.content_length


@pytest.mark.parametrize("name, attribute", (
    ("HTTP_IF_MATCH", "headers.if_match"),
    ("HTTP_IF_NONE_MATCH", "headers.if_none_match"),
))
def test_etags(name, attribute):
    assert attrgetter(attribute)(Request({})) is None
    etags = attrgetter(attribute)(
        Request({name: '"a", W/"b"'}))
    assert etags == ETags([ETag("a"), ETag("b", weak=True)])


@pytest.mark.parametrize("scheme, port, expected", (
    ("http", "80", "http://server"),
    ("https", "443", "https://server"),
    ("http", "8080", "http://server:8080"),
    ("https", "80", "https://server:80"),
    ("https", "", "https://server"),
))
def test_application_uri_without_host(scheme, port, expected):
    request = Request({
        "wsgi.url_scheme": scheme,
        "SERVER_NAME": "server", "SERVER_PORT": port})
    assert request.application_uri == expected


def test_context_is_removed_after_an_error():
    request = Request({})
    with pytest.raises(HTTPError):
        with request.bind(Registry()):
            raise HTTPError(404)
    assert request.services is None


def test_any_header():
    headers = Request({
        "HTTP_X_CUSTOM": "value", "HTTP_X_EMPTY": "",
        "CONTENT_TYPE": "text/plain", "REQUEST_METHOD": "GET"}).headers
    assert headers.get("X-Custom") == headers.get("x-custom") == "value"
    assert headers.get("Content-Type") == "text/plain"
    assert headers.get("X-Empty") is None
    assert headers.get("X-Missing", "default") == "default"
    # What the server says is not a header.
    assert headers.get("Request-Method") is None


def test_headers_are_parsed_once():
    request = Request({"HTTP_ACCEPT": "text/html"})
    assert request.headers.accept is request.headers.accept
    with pytest.raises(AttributeError):
        request.headers.accept = None
    with pytest.raises(AttributeError):
        request.headers = None


def test_shortcuts():
    request = Request({
        "CONTENT_TYPE": "text/plain", "HTTP_COOKIE": "name=value",
        "HTTP_HOST": "Localhost:8080", "SERVER_NAME": "server"})
    assert request.content_type is request.headers.content_type
    assert request.cookies is request.headers.cookies
    assert request.host == ("localhost", 8080)
    assert request.domain == "localhost"

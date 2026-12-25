import pytest
from kettu.exceptions import HTTPError, ParsingException
from kettu.headers import ETag, ETags
from svcs import Registry
from wolf.app.request import Request


@pytest.mark.parametrize("name, attribute, expected", (
    ("CONTENT_LENGTH", "content_length", None),
    ("CONTENT_TYPE", "content_type", None),
    ("HTTP_COOKIE", "cookies", None),
    ("HTTP_RANGE", "range", None),
    ("PATH_INFO", "path", "/"),
))
def test_missing_or_empty_variable(name, attribute, expected):
    """A server can omit an empty variable: both mean the same."""
    assert getattr(Request({}), attribute) == expected
    assert getattr(Request({name: ""}), attribute) == expected


def test_missing_mandatory_variable():
    with pytest.raises(HTTPError) as exc:
        Request({}).body
    assert exc.value.status == 400


def test_content_length():
    assert Request({"CONTENT_LENGTH": "12"}).content_length == 12
    for value in ("abc", "-1", "1_000", "²"):
        with pytest.raises(ParsingException):
            Request({"CONTENT_LENGTH": value}).content_length


@pytest.mark.parametrize("name, attribute", (
    ("HTTP_IF_MATCH", "if_match"),
    ("HTTP_IF_NONE_MATCH", "if_none_match"),
))
def test_etags(name, attribute):
    assert getattr(Request({}), attribute) == ETags()
    etags = getattr(Request({name: '"a", W/"b"'}), attribute)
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
        with request(Registry()):
            raise HTTPError(404)
    assert request.context is None

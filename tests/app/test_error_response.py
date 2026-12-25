import pytest
from unittest.mock import Mock
from webtest.app import TestRequest as EnvironBuilder
from kettu.exceptions import ContentTooLarge, HTTPError, ParsingException
from kettu.response import ResponseHeaders
from wolf.app import Application


PLAIN_TEXT = "text/plain;charset=utf-8"


def call(error):
    """Give the status, the headers and the body for an error."""
    app = Application(resolver=Mock(resolve=Mock(side_effect=error)))
    start_response = Mock()
    body = b"".join(app(EnvironBuilder.blank("/").environ, start_response))
    status, headers = start_response.call_args.args
    if body:
        # The last one: it is added by the response.
        assert headers.pop() == ("content-length", str(len(body)))
    return status, headers, body


@pytest.mark.parametrize("error, status", (
    (HTTPError(404), "404 Not Found"),
    (HTTPError(403, "<b>Not yours</b>"), "403 Forbidden"),
    (ParsingException("Malformed."), "400 Bad Request"),
    (ContentTooLarge("Too large."), "413 "),
    (RuntimeError("Unexpected"), "500 Internal Server Error"),
))
def test_error_response_is_plain_text(error, status):
    found, headers, body = call(error)
    assert found.startswith(status)
    assert headers == [("content-type", PLAIN_TEXT)]


@pytest.mark.parametrize("status, name, value", (
    (401, "WWW-Authenticate", 'Basic realm="wolf"'),
    (405, "Allow", "GET, HEAD"),
    (416, "Content-Range", "bytes */10"),
))
def test_error_response_headers(status, name, value):
    found, headers, body = call(HTTPError(status, headers={name: value}))
    assert found.startswith(str(status))
    assert dict(headers) == {
        name.lower(): value, "content-type": PLAIN_TEXT}


def test_error_response_content_type_of_the_error():
    error = HTTPError(
        422, '{"error": "name"}', {"Content-Type": "application/json"})
    status, headers, body = call(error)
    assert headers == [("content-type", "application/json")]
    assert body == b'{"error": "name"}'


def test_error_response_without_body():
    status, headers, body = call(HTTPError(304, headers={"ETag": '"abc"'}))
    assert headers == [("etag", '"abc"')]
    assert body == b""


def test_error_response_shared_headers():
    shared = ResponseHeaders({"Allow": "GET"})
    shared.cookies["name"] = "name=value"
    status, headers, body = call(HTTPError(405, headers=shared))
    assert ("set-cookie", "name=value") in headers
    assert "Content-Type" not in shared


@pytest.mark.parametrize("error, body", (
    (HTTPError(404), b"Nothing matches the given URI"),
    (RuntimeError("Unexpected"), b"Server got itself in trouble"),
))
def test_error_response_describes_the_error(error, body):
    assert call(error)[2] == body

import pytest
from unittest.mock import Mock
from wolf.app.response import Response


def call(response, method="GET"):
    start_response = Mock()
    result = response({"REQUEST_METHOD": method}, start_response)
    body = b"".join(result)
    result.close()
    return dict(start_response.call_args.args[1]), body


@pytest.mark.parametrize("body, length", (
    (b"abc", "3"),
    # In bytes, not in characters.
    ("été", "5"),
    ("", "0"),
    # The description of the status.
    (None, "35"),
))
def test_content_length_of_a_known_body(body, length):
    headers, sent = call(Response(200, body=body))
    assert headers == {"content-length": length}
    assert len(sent) == int(length)


def test_content_length_of_a_stream():
    headers, body = call(Response(200, body=iter([b"a", b"b"])))
    assert headers == {}
    assert body == b"ab"


@pytest.mark.parametrize("status", (204, 205, 304))
def test_content_length_without_body(status):
    assert call(Response(status, body="ignored")) == ({}, b"")


def test_content_length_already_given():
    headers, _ = call(Response(200, "abc", {"Content-Length": "3"}))
    assert headers == {"content-length": "3"}


def test_content_length_of_a_head():
    # The one of the GET, when it is known.
    assert call(Response(200, "abc"), "HEAD") == (
        {"content-length": "3"}, b"")
    assert call(Response(200), "HEAD") == ({}, b"")
    assert call(Response(200, iter([b"a"])), "HEAD") == ({}, b"")


@pytest.mark.parametrize("body", ("abc", iter([b"abc"])))
def test_content_length_and_finishers(body):
    response = Response(200, body=body)
    finisher = Mock()
    response.add_finisher(finisher)
    call(response)
    finisher.assert_called_once_with(response)
    # The response is left untouched: it can be sent again.
    assert "Content-Length" not in response.headers

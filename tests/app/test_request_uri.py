import pytest
from urllib.parse import parse_qsl, urlsplit
from wolf.app.request import Request


def create_request(query, **environ):
    return Request({
        "wsgi.url_scheme": "http", "HTTP_HOST": "localhost",
        "PATH_INFO": "/", "QUERY_STRING": query, **environ})


@pytest.mark.parametrize("query", (
    "key=1",
    "a=1&b=2&a=3",
    "q=a+b%20c",
    "q=%C3%A9t%C3%A9&next=/page?x=1",
    "rate=100%25",
    "flag",
))
def test_request_uri_keeps_the_query(query):
    request = create_request(query)
    assert request.uri() == f"http://localhost/?{query}"
    assert request.uri(include_query=False) == "http://localhost/"


def test_request_uri_without_query():
    assert create_request("").uri() == "http://localhost/"


def test_request_uri_can_be_followed():
    query = "q=%C3%A9t%C3%A9&next=%2Fpage%3Fx%3D1%26y%3D2"
    followed = urlsplit(create_request(query).uri()).query
    assert parse_qsl(followed) == [("q", "été"), ("next", "/page?x=1&y=2")]


@pytest.mark.parametrize("query, expected", (
    # Not encoded by the client: as the server gives it, then in an URI.
    ("q=été".encode().decode("latin-1"), "q=%C3%A9t%C3%A9"),
    ("q=été".encode(), "q=%C3%A9t%C3%A9"),
    ("q=\"><script>'", "q=%22%3E%3Cscript%3E%27"),
    ("q=a b#c", "q=a%20b%23c"),
))
def test_request_uri_encodes_what_is_not_allowed(query, expected):
    assert create_request(query).uri() == f"http://localhost/?{expected}"


def test_request_uri_path():
    path = "/été/a b?".encode().decode("latin-1")
    request = create_request("a=1", PATH_INFO=path)
    assert request.uri() == "http://localhost/%C3%A9t%C3%A9/a%20b%3F?a=1"

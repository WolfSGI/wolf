import pytest
import socket
from io import BytesIO
from threading import Thread
from wsgiref.simple_server import WSGIRequestHandler, make_server
from kettu.exceptions import HTTPError, ParsingException
from wolf.app import Application
from wolf.app.nodes import Mapping
from wolf.app.parsers import BodyParser, parser
from wolf.app.request import Request
from wolf.resolvers.routing import RouteResolver
from wolf.app.response import Response


FORM = "application/x-www-form-urlencoded"


class Connection(BytesIO):
    """The body, then what a server without any end would wait for."""

    def read(self, size=-1):
        data = super().read(size)
        if size < 0 or len(data) < size:
            raise TimeoutError("The server is waiting for the client.")
        return data


def create_request(body, cls=Request, content_type=FORM, **environ):
    return cls({
        "CONTENT_TYPE": content_type, "wsgi.input": body, **environ})


def refusal(request):
    with pytest.raises(HTTPError) as exc:
        request.data
    return exc.value.status, exc.value.body


@pytest.mark.parametrize("terminated", (True, False))
def test_body_stops_at_its_length(terminated):
    # What follows is the next request.
    body = Connection(b"name=valueGET / HTTP/1.1")
    request = create_request(
        body, CONTENT_LENGTH="10", **{"wsgi.input_terminated": terminated})
    assert request.data.form == [("name", "value")]
    assert body.tell() == 10


def test_body_shorter_than_its_length():
    request = create_request(BytesIO(b"name=val"), CONTENT_LENGTH="10")
    assert refusal(request) == (
        400, b"The body of the request is truncated.")


@pytest.mark.parametrize("length", ("abc", "-1", "1" * 30))
def test_body_with_a_malformed_length(length):
    body = Connection(b"name=value")
    with pytest.raises(ParsingException):
        create_request(body, CONTENT_LENGTH=length).data
    assert body.tell() == 0


@pytest.mark.parametrize("length", ({}, {"CONTENT_LENGTH": ""}))
def test_body_without_length(length):
    # There is no body: nothing is read.
    request = create_request(Connection(b""), **length)
    assert refusal(request) == (400, b"The body of the request is empty.")

    # Unless the server tells where it ends.
    request = create_request(
        BytesIO(b"name=value"), **length, **{"wsgi.input_terminated": True})
    assert request.data.form == [("name", "value")]


@pytest.mark.parametrize("length", ({}, {"CONTENT_LENGTH": "3"}))
def test_chunked_body(length):
    # The server decoded it. The length can't be trusted.
    environ = {"HTTP_TRANSFER_ENCODING": "chunked", **length}
    request = create_request(
        BytesIO(b"name=value"), **environ, **{"wsgi.input_terminated": True})
    assert request.data.form == [("name", "value")]

    # The server left it as it is.
    request = create_request(Connection(b"a\r\nname=value\r\n"), **environ)
    assert refusal(request)[0] == 411


class SmallRequest(Request):
    body_parser = BodyParser(parser, max_size=10)


def test_body_announced_as_too_large():
    # It is refused without being read.
    body = Connection(b"name=value!")
    request = create_request(body, SmallRequest, CONTENT_LENGTH="11")
    assert refusal(request) == (
        413, b"The body of the request is too large.")
    assert body.tell() == 0


@pytest.mark.parametrize("environ", (
    {}, {"HTTP_TRANSFER_ENCODING": "chunked"},
    {"HTTP_TRANSFER_ENCODING": "chunked", "CONTENT_LENGTH": "3"},
))
def test_body_of_an_unknown_length_too_large(environ):
    body = BytesIO(b"name=" + b"x" * 1000)
    request = create_request(
        body, SmallRequest, **environ, **{"wsgi.input_terminated": True})
    assert refusal(request)[0] == 413
    assert body.tell() == 11


def test_charsets_of_the_parts():
    """They are those of the parser of the request, not of the shared one."""
    def parse(charsets, charset):
        class MyRequest(Request):
            body_parser = BodyParser(parser, charsets=charsets)

        body = (
            b'--frontier\r\nContent-Disposition: form-data; name="name"\r\n'
            b"Content-Type: text/plain; charset=" + charset.encode()
            + b"\r\n\r\n" + "é".encode(charset) + b"\r\n--frontier--\r\n")
        return create_request(
            BytesIO(body), MyRequest, "multipart/form-data; boundary=frontier",
            CONTENT_LENGTH=str(len(body)))

    assert parse(["cp437"], "cp437").data.form == [("name", "é")]
    assert refusal(parse(["utf-8"], "latin-1")) == (
        400, b"Charset is not supported.")


def create_application(**options):
    app = Application(resolver=RouteResolver(), **options)

    @app.resolver.router.register("/", methods=["POST"])
    def view(request):
        return Response(200, body=request.data.form[0][1])

    return app


def test_request_class_of_an_application():
    node = Mapping({
        "/small": create_application(request_cls=SmallRequest),
        "/default": create_application(),
    })
    answers = []
    for path in ("/small", "/default"):
        node({
            "REQUEST_METHOD": "POST", "PATH_INFO": path,
            "CONTENT_TYPE": FORM, "CONTENT_LENGTH": "11",
            "wsgi.input": BytesIO(b"name=value!"),
        }, lambda status, headers: answers.append(status))
    assert answers == ["413 Content Too Large", "200 OK"]


def test_body_with_a_server_that_waits():
    """The client waits for the answer, with the connection still open."""
    class Handler(WSGIRequestHandler):
        def log_message(self, *args):
            pass

    with make_server(
            "127.0.0.1", 0, create_application(),
            handler_class=Handler) as server:
        Thread(target=server.handle_request, daemon=True).start()
        with socket.create_connection(server.server_address, 5) as client:
            client.sendall(
                b"POST / HTTP/1.1\r\nHost: localhost\r\n"
                b"Content-Type: application/x-www-form-urlencoded\r\n"
                b"Content-Length: 10\r\n\r\nname=value")
            assert client.recv(1000).startswith(b"HTTP/1.0 200 OK")

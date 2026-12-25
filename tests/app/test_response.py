import pytest
import webtest
from unittest.mock import Mock
from http import HTTPStatus
from kettu.response import ResponseHeaders
from wolf.app.response import Response


def test_can_set_status_from_numeric_value():
    response = Response(202)
    assert response.status == HTTPStatus.ACCEPTED


def test_raises_if_code_is_unknown():
    with pytest.raises(ValueError):
        Response(999)


def test_wrong_body_type():
    environ = {
        'PATH_INFO': '/'
    }
    response = Response(200, body=object())
    start_response = Mock()
    with pytest.raises(TypeError):
        list(response(environ, start_response))

    # The server can still answer something else.
    start_response.assert_not_called()


def test_bytes_representation_bodyless():
    app = webtest.TestApp(
        Response(HTTPStatus.ACCEPTED, headers={"Content-Type": "text/plain"})
    )
    response = app.get('/')
    assert response.status_int == 202
    assert response.body == b''
    assert list(response.headers.items()) == [
        ('content-type', 'text/plain'), ('content-length', '0')]


def test_representation_with_body():
    app = webtest.TestApp(
        Response(
            HTTPStatus.OK,
            body="Super",
            headers={"Content-Type": "text/plain"}
        )
    )
    response = app.get('/')
    assert response.status_int == 200
    assert response.body == b'Super'
    assert list(response.headers.items()) == [
        ('content-type', 'text/plain'), ('content-length', '5')]


def test_representation_bodyless_with_body():
    app = webtest.TestApp(
        Response(
            HTTPStatus.NO_CONTENT, body="Super")
    )
    response = app.get('/')
    assert response.status_int == 204
    assert response.body == b''
    assert list(response.headers.items()) == []


def test_304_no_content_type():
    app = webtest.TestApp(
        Response(HTTPStatus.NOT_MODIFIED)
    )
    response = app.get('/')
    assert response.status_int == 304
    assert response.body == b''
    assert list(response.headers.items()) == []


def test_1XX_no_content_type():
    app = webtest.TestApp(
        Response(HTTPStatus.CONTINUE)
    )
    response = app.get('/', status=100)
    assert response.status_int == 100
    assert response.body == b''
    assert list(response.headers.items()) == []


def test_response_cookies():
    response = Response()
    assert response.cookies == {}
    assert response.cookies is response.headers.cookies


def test_finishers():
    from collections import deque

    response = Response()
    assert response._finishers is None
    assert response.close() is None

    task = Mock()
    response.add_finisher(task)
    assert response._finishers is not None
    assert isinstance(response._finishers, deque)
    assert len(response._finishers) == 1
    assert task.called is False

    response.close()
    assert task.called is True
    assert task.assert_called_with(response) is None


def test_finishers_order():
    calls = []

    def tasker(num):
        def task(response):
            calls.append(num)
        return task

    response = Response()
    response.add_finisher(tasker(1))
    response.add_finisher(tasker(2))
    response.add_finisher(tasker(3))
    response.close()

    assert calls == [1, 2, 3]

    response.add_finisher(tasker(3))
    response.add_finisher(tasker(2))
    response.add_finisher(tasker(1))
    response.close()
    assert calls == [1, 2, 3, 3, 2, 1]


def test_exception_finisher():

    calls = []

    def tasker(num):
        def task(response):
            if num == 2:
                raise RuntimeError('I do not want a 2')
            calls.append(num)
        return task

    response = Response()
    response.add_finisher(tasker(1))
    response.add_finisher(tasker(2))
    response.add_finisher(tasker(3))

    with pytest.raises(RuntimeError):
        response.close()

    assert calls == [1]
    assert len(response._finishers) == 1  # tasker(3) never popped.

    # We can resume by calling close again.
    # Note that the task responsible for the exception is lost at
    # thus point.
    response.close()
    assert calls == [1, 3]
    assert len(response._finishers) == 0


@pytest.mark.parametrize("create", (
    lambda headers: Response(200, "body", headers),
    lambda headers: Response.json({}, headers=headers),
    lambda headers: Response.html("body", headers=headers),
    lambda headers: Response.redirect("/", headers=headers),
))
def test_headers_are_not_shared(create):
    shared = ResponseHeaders({"X-Name": "value"})
    shared.cookies["known"] = "known=1"
    response = create(shared)
    response.headers["X-Other"] = "other"
    response.cookies["new"] = "new=1"
    assert response.headers["X-Name"] == "value"
    assert set(response.cookies) == {"known", "new"}
    assert dict(shared) == {
        "x-name": "value", "set-cookie": ("known=1",)}


def test_headers_received_several_times():
    response = Response(headers=[("Vary", "Accept"), ("Vary", "Cookie")])
    assert response.headers["Vary"] == "Accept, Cookie"


@pytest.mark.parametrize("read", (1, 2))
def test_stream_is_closed_with_the_response(read):
    calls = []

    def stream():
        try:
            yield b"a"
            yield b"b"
        finally:
            calls.append("stream")

    response = Response(200, body=stream())
    response.add_finisher(lambda response: calls.append("finisher"))
    result = response({}, Mock())
    blocks = iter(result)
    for _ in range(read):
        next(blocks)
    assert calls == []

    # The server does it, even if the client left.
    result.close()
    assert calls == ["stream", "finisher"]

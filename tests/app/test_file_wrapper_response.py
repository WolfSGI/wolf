import pytest
from io import BytesIO
from itertools import islice
from pathlib import Path
from unittest.mock import Mock
from wolf.app.response import FileWrapperResponse, Response


@pytest.mark.parametrize("content, blocks", (
    (b"", []),
    (b"abc", [b"abc"]),
    (b"abcd", [b"abcd"]),
    (b"abcdefghij", [b"abcd", b"efgh", b"ij"]),
))
def test_file_wrapper_response_without_server_wrapper(content, blocks):
    file = BytesIO(content)
    start_response = Mock()
    body = FileWrapperResponse(file, block_size=4)({}, start_response)
    # Not list(): it should stop by itself.
    assert list(islice(body, 10)) == blocks
    assert start_response.call_args.args[0] == "200 OK"

    # The server has to call it, even if the client left.
    body.close()
    assert file.closed


def test_file_wrapper_response_path(tmp_path):
    path = tmp_path / "file.txt"
    path.write_bytes(b"content")
    body = FileWrapperResponse(path)({}, Mock())
    assert b"".join(islice(body, 10)) == b"content"
    body.close()
    with pytest.raises(ValueError, match="closed file"):
        next(body)


def test_file_wrapper_response_with_server_wrapper():
    file = BytesIO(b"content")
    wrapper = Mock()
    body = FileWrapperResponse(file, block_size=4)(
        {"wsgi.file_wrapper": wrapper}, Mock())
    assert body is wrapper.return_value
    wrapper.assert_called_once_with(file, 4)


@pytest.mark.parametrize("method", ("GET", "HEAD"))
@pytest.mark.parametrize("body, error", (
    (Path("/does/not/exist"), FileNotFoundError),
    ("/does/not/exist", TypeError),
))
def test_file_wrapper_response_error(method, body, error):
    start_response = Mock()
    with pytest.raises(error):
        FileWrapperResponse(body)({"REQUEST_METHOD": method}, start_response)
    # The server can still answer something else.
    start_response.assert_not_called()


def test_file_wrapper_response_length(tmp_path):
    path = tmp_path / "file.txt"
    path.write_bytes(b"content")
    started = BytesIO(b"content")
    started.read(3)
    for response, expected in (
            (FileWrapperResponse(path), "7"),
            (FileWrapperResponse(BytesIO(b"content")), "7"),
            # Only what remains to be read is sent.
            (FileWrapperResponse(started), "4"),
            (FileWrapperResponse(path, headers={"Content-Length": "1"}), "1"),
    ):
        start_response = Mock()
        response({}, start_response).close()
        headers = dict(start_response.call_args.args[1])
        assert headers["content-length"] == expected


def test_file_wrapper_response_without_body():
    file = BytesIO(b"content")
    start_response = Mock()
    body = FileWrapperResponse(file, 304)({}, start_response)
    assert list(body) == []
    start_response.assert_called_once_with("304 Not Modified", [])


@pytest.mark.parametrize("method", ("GET", "HEAD"))
def test_file_wrapper_response_finishers(method):
    response = FileWrapperResponse(BytesIO(b"content"))
    assert isinstance(response, Response)
    finisher = Mock()
    response.add_finisher(finisher)
    body = response({"REQUEST_METHOD": method}, Mock())
    assert b"".join(body) == (b"content" if method == "GET" else b"")
    finisher.assert_not_called()
    body.close()
    finisher.assert_called_once_with(response)

import pytest
from io import BytesIO
from itertools import islice
from unittest.mock import Mock
from wolf.app.response import FileWrapperResponse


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

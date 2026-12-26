import pytest
from io import BytesIO
from unittest.mock import Mock
from wolf.app.response import FileWrapperResponse


ETAG = '"v1"'
DATE = "Fri, 25 Dec 2026 10:00:00 GMT"
OLD = "Thu, 24 Dec 2026 10:00:00 GMT"


@pytest.fixture
def path(tmp_path):
    path = tmp_path / "file.txt"
    path.write_bytes(b"0123456789")
    return path


def whole_file(file, size):
    """What some servers do: they ignore the Content-Length."""
    return [file.read()]


def send(response, method="GET", **headers):
    start_response = Mock()
    body = response({
        "REQUEST_METHOD": method,
        "wsgi.file_wrapper": whole_file,
        **{f"HTTP_{name.upper()}": value for name, value in headers.items()},
    }, start_response)
    content = b"".join(body)
    if hasattr(body, "close"):
        body.close()
    status, received = start_response.call_args.args
    names = [name for name, _ in received]
    assert len(names) == len(set(names))
    return int(status[:3]), dict(received), content


@pytest.mark.parametrize("asked, content, content_range", (
    ("bytes=0-0", b"0", "bytes 0-0/10"),
    ("bytes=2-6", b"23456", "bytes 2-6/10"),
    ("bytes=7-", b"789", "bytes 7-9/10"),
    ("bytes=-3", b"789", "bytes 7-9/10"),
    ("bytes=0-", b"0123456789", "bytes 0-9/10"),
    # What is after the end is left out.
    ("bytes=8-100", b"89", "bytes 8-9/10"),
    ("bytes=-100", b"0123456789", "bytes 0-9/10"),
    ("Bytes=0-1", b"01", "bytes 0-1/10"),
    # A single part remains.
    ("bytes=0-3,4-6", b"0123456", "bytes 0-6/10"),
    ("bytes=0-3,20-30", b"0123", "bytes 0-3/10"),
))
def test_part(path, asked, content, content_range):
    # Smaller than most of the parts.
    response = FileWrapperResponse(path, block_size=2)
    status, headers, body = send(response, range=asked)
    assert status == 206
    assert body == content
    assert headers["content-range"] == content_range
    assert headers["content-length"] == str(len(content))


@pytest.mark.parametrize("asked", ("bytes=10-", "bytes=10-20,30-"))
def test_not_satisfiable(path, asked):
    response = FileWrapperResponse(
        path, headers={"Cache-Control": "max-age=3600", "X-Name": "a"})
    status, headers, body = send(response, range=asked)
    assert status == 416
    assert body == b""
    assert headers["content-range"] == "bytes */10"
    assert headers["content-length"] == "0"
    # A cache would give it to those who want the whole file.
    assert headers["cache-control"] == "no-store"
    # Those of the middlewares are kept.
    assert headers["x-name"] == "a"


@pytest.mark.parametrize("asked", (
    "", "bytes", "bytes=", "bytes=a-b", "bytes=5-2", "bytes=-0",
    "lines=1-2", f"bytes=0-{'9' * 5000}",
    # Allowed by the norm, instead of a multipart body.
    "bytes=0-1,5-6",
))
def test_ignored(path, asked):
    status, headers, body = send(FileWrapperResponse(path), range=asked)
    assert status == 200
    assert body == b"0123456789"
    assert headers == {"accept-ranges": "bytes", "content-length": "10"}


def test_head(path):
    """Range is only defined for GET."""
    status, headers, body = send(
        FileWrapperResponse(path), "HEAD", range="bytes=0-1")
    assert status == 200
    assert headers == {"accept-ranges": "bytes", "content-length": "10"}


def test_other_status(path):
    status, _, body = send(FileWrapperResponse(path, 404), range="bytes=0-1")
    assert status == 404
    assert body == b"0123456789"


def test_empty_file(path):
    path.write_bytes(b"")
    status, headers, body = send(FileWrapperResponse(path), range="bytes=0-")
    assert status == 200
    assert headers["content-length"] == "0"


@pytest.mark.parametrize("sent, if_range, expected", (
    ({"ETag": ETAG}, ETAG, 206),
    ({"ETag": ETAG}, '"v2"', 200),
    ({"Last-Modified": DATE}, DATE, 206),
    ({"Last-Modified": DATE}, OLD, 200),
    ({"ETag": ETAG, "Last-Modified": DATE}, DATE, 206),
    # RFC 9110 § 13.1.5: the comparison is the strong one.
    ({"ETag": 'W/"v1"'}, 'W/"v1"', 200),
    ({"ETag": 'W/"v1"'}, ETAG, 200),
    ({}, ETAG, 200),
    ({}, "not a date", 200),
))
def test_if_range(path, sent, if_range, expected):
    status, _, body = send(
        FileWrapperResponse(path, headers=sent),
        range="bytes=8-", if_range=if_range)
    assert status == expected
    assert body == (b"89" if expected == 206 else b"0123456789")


def test_if_range_before_the_size(path):
    """The part may not exist anymore: the client needs the new version."""
    status, _, body = send(
        FileWrapperResponse(path, headers={"ETag": ETAG}),
        range="bytes=50-", if_range='"v2"')
    assert status == 200


def test_accept_ranges_none(path):
    response = FileWrapperResponse(path, headers={"Accept-Ranges": "none"})
    status, headers, body = send(response, range="bytes=0-1")
    assert status == 200
    assert headers["accept-ranges"] == "none"


def test_bytesio():
    """Only if the developer tells that the content is always the same."""
    status, headers, body = send(
        FileWrapperResponse(BytesIO(b"0123456789")), range="bytes=2-3")
    assert (status, body) == (200, b"0123456789")
    assert "accept-ranges" not in headers

    file = BytesIO(b"---0123456789")
    file.read(3)  # What was read is not sent.
    status, headers, body = send(
        FileWrapperResponse(file, headers={"Accept-Ranges": "bytes"}),
        range="bytes=2-3")
    assert (status, body) == (206, b"23")
    assert headers["content-range"] == "bytes 2-3/10"
    assert file.closed


@pytest.mark.parametrize("finishers", (0, 1))
def test_part_is_closed(path, monkeypatch, finishers):
    """Even if the client left before the first block."""
    file = path.open("rb")
    monkeypatch.setattr(type(path), "open", lambda self, mode: file)
    response = FileWrapperResponse(path)
    finisher = Mock()
    for _ in range(finishers):
        response.add_finisher(finisher)
    body = response(
        {"REQUEST_METHOD": "GET", "HTTP_RANGE": "bytes=0-1"}, Mock())
    assert not file.closed
    body.close()
    assert file.closed
    assert finisher.call_count == finishers


def test_part_of_a_missing_file(path):
    path.unlink()
    start_response = Mock()
    with pytest.raises(FileNotFoundError):
        FileWrapperResponse(path)({"HTTP_RANGE": "bytes=0-1"}, start_response)
    start_response.assert_not_called()

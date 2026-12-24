import pytest
from io import BytesIO
from kettu.datastructures import Data
from kettu.exceptions import HTTPError
from wolf.app.parsers import MAX_BODY_SIZE, BodyParser, parser


FORM = "application/x-www-form-urlencoded"
MULTIPART = "multipart/form-data; boundary=frontier"
UPLOAD = (
    b'--frontier\r\nContent-Disposition: form-data; name="file"; '
    b'filename="file.txt"\r\n\r\n' + b"x" * 20000 + b'\r\n--frontier--\r\n')


@pytest.fixture
def max_size(monkeypatch):
    """Sets the limit of the shared parser, restored after the test."""
    def set_max_size(value):
        monkeypatch.setattr(parser, "max_size", value)
    return set_max_size


@pytest.mark.parametrize("content_type, body", (
    ("application/json", b'"value"'),
    (FORM, b"name=value"),
    (MULTIPART, UPLOAD),
))
def test_max_body_size(max_size, content_type, body):
    for allowed in (len(body), None):
        max_size(allowed)
        data = parser.parse(BytesIO(body), content_type)
        assert data.form or data.json

    max_size(len(body) - 1)
    with pytest.raises(HTTPError) as exc:
        parser.parse(BytesIO(body), content_type)
    assert exc.value.status == 413
    assert exc.value.body == b"The body of the request is too large."


def test_max_body_size_by_default():
    assert BodyParser().max_size == parser.max_size == MAX_BODY_SIZE


def test_max_body_size_stops_reading(max_size):
    max_size(10)
    body = BytesIO(b"name=" + b"x" * 100000)
    with pytest.raises(HTTPError):
        parser.parse(body, FORM)
    assert body.tell() == 11


@pytest.mark.parametrize("read", (
    lambda body: body.read(),
    lambda body: b"".join(iter(lambda: body.read(3), b"")),
    lambda body: b"".join(body),
    lambda body: body.readline() + body.readline(),
))
def test_max_body_size_ways_to_read(read):
    # A parser can read the body as any other file.
    custom = BodyParser(max_size=12)

    @custom.register("text/plain")
    def parse_text(body, mimetype, /, **options):
        return Data(form=[("text", read(body))])

    content = b"line 1\nline2"
    data = custom.parse(BytesIO(content), "text/plain")
    assert data.form == [("text", content)]
    with pytest.raises(HTTPError):
        custom.parse(BytesIO(content + b"!"), "text/plain")

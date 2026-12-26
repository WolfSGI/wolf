import pytest
from io import BytesIO
from kettu.exceptions import HTTPError
from kettu.parsers.multipart import MAX_PARTS, MAX_TEXT_SIZE
from wolf.app.parsers import parser


CONTENT_TYPE = "multipart/form-data; boundary=frontier"
END = b"--frontier--\r\n"


def part(value, name="name", filename=None):
    disposition = f'form-data; name="{name}"'
    if filename is not None:
        disposition += f'; filename="{filename}"'
    return (
        f"--frontier\r\nContent-Disposition: {disposition}\r\n\r\n".encode()
        + value + b"\r\n")


def parse(body):
    return parser.parse(BytesIO(body), CONTENT_TYPE)


def test_multipart_parser_form():
    # The file is read in several times.
    content = b"0123456789" * 2000
    form = parse(
        part(b"value") + part(content, "file", "file.txt") + END).form
    (name, value), (file_name, file) = form
    assert (name, value) == ("name", "value")
    assert (file_name, file.filename) == ("file", "file.txt")
    assert file.read() == content


@pytest.mark.parametrize("body, status, message", (
    (part(b"") * (MAX_PARTS + 1) + END, 413,
     b"Multipart form has too many parts."),
    (part(b"a" * (MAX_TEXT_SIZE + 1)) + END, 413,
     b"Multipart form has too much text."),
    (b"no frontier", 400, b"Multipart body is truncated."),
    (b"--frontier\r\nX-Name: value\r\n\r\nvalue\r\n" + END, 400,
     b"Multipart body is malformed: "
     b"Missing Content-Disposition segment header."),
    # The connection was lost, or the client is wrong.
    (part(b"value"), 400, b"Multipart body is truncated."),
    (part(b"value") + part(b"content", "file", "file.txt")[:-4], 400,
     b"Multipart body is truncated."),
))
def test_multipart_parser_refused_body(body, status, message):
    with pytest.raises(HTTPError) as exc:
        parse(body)
    assert exc.value.status == status
    assert exc.value.body == message


def test_multipart_parser_empty_form():
    # This is what a browser sends for a form without any field.
    assert parse(END).form == []


@pytest.mark.parametrize("boundary", (
    "----=_Part_1",  # The java clients.
    "a b:c/d?e",
))
def test_multipart_parser_quoted_boundary(boundary):
    # Some characters are only allowed between quotes.
    body = (part(b"value") + END).replace(b"frontier", boundary.encode())
    data = parser.parse(
        BytesIO(body), f'multipart/form-data; boundary="{boundary}"')
    assert data.form == [("name", "value")]

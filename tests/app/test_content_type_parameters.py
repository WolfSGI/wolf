import pytest
from io import BytesIO
from kettu.datastructures import Data
from kettu.exceptions import HTTPError
from wolf.app.parsers import BodyParser, parser


FORM = "application/x-www-form-urlencoded"
JSON = "application/json"
MULTIPART = "multipart/form-data; boundary=frontier"

BODIES = {
    FORM: b"name=value",
    JSON: b'"value"',
    MULTIPART: (
        b'--frontier\r\nContent-Disposition: form-data; name="name"\r\n\r\n'
        b'value\r\n--frontier--\r\n'),
}


@pytest.fixture
def charsets(monkeypatch):
    """Those of the shared parser, restored after the test."""
    monkeypatch.setattr(parser, "charsets", set(parser.charsets))


@pytest.mark.parametrize("content_type", BODIES)
@pytest.mark.parametrize("parameter", (
    "version=1", "charset=utf-8", "body=1", "mimetype=1", "options=1"))
def test_content_type_unknown_parameter(content_type, parameter):
    body = BODIES[content_type]
    expected = parser.parse(BytesIO(body), content_type)
    assert expected.form or expected.json
    assert parser.parse(
        BytesIO(body), f"{content_type}; {parameter}") == expected


@pytest.mark.parametrize("charset", (
    "utf-8", "UTF8", "latin1", "ISO-8859-1", "windows-1252", "latin9",
    "macintosh", "GB18030"))
def test_content_type_supported_charset(charset):
    body = "name=é".encode(charset)
    assert parser.parse(
        BytesIO(body), f"{FORM}; charset={charset}").form == [("name", "é")]


@pytest.mark.parametrize("content_type", BODIES)
@pytest.mark.parametrize("charset", (
    "nope", "punycode", "utf-7", "unicode_escape", "zlib", '""'))
def test_content_type_refused_charset(content_type, charset):
    with pytest.raises(HTTPError) as exc:
        parser.parse(
            BytesIO(BODIES[content_type]),
            f"{content_type}; charset={charset}")
    assert exc.value.status == 400
    assert exc.value.body == b"Charset is not supported."


def test_content_type_allowed_charset(charsets):
    parser.allow_charset("cp437")
    text = "été"

    # Under another of its names.
    data = parser.parse(
        BytesIO(b"name=" + text.encode("cp437")), f"{FORM}; charset=IBM437")
    assert data.form == [("name", text)]

    # For a part of a form as well.
    body = BODIES[MULTIPART].replace(b"value", text.encode("cp437"))
    body = body.replace(
        b"\r\n\r\n", b"\r\nContent-Type: text/plain; charset=cp437\r\n\r\n", 1)
    assert parser.parse(BytesIO(body), MULTIPART).form == [("name", text)]


def test_content_type_charsets_of_a_parser():
    custom = BodyParser(charsets=["utf-8"])

    @custom.register("text/plain")
    def parse_text(body, mimetype, /, charset="utf-8", **options):
        return Data(form=[("text", body.read().decode(charset))])

    data = custom.parse(BytesIO(b"text"), "text/plain; charset=UTF8")
    assert data.form == [("text", "text")]
    with pytest.raises(HTTPError):
        custom.parse(BytesIO(b"text"), "text/plain; charset=latin1")


def test_content_type_unknown_charset_of_the_developer():
    with pytest.raises(ValueError, match="'nope' is not a known charset."):
        BodyParser(charsets=["nope"])

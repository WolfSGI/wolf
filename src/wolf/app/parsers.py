import codecs
import orjson
import re
import typing as t
from http import HTTPStatus
from io import RawIOBase
from urllib.parse import parse_qsl
from kettu.constants import WEB_CHARSETS
from kettu.parsers.multipart import Multipart, charset_key
from kettu.exceptions import ContentTooLarge, HTTPError
from kettu.datastructures import Data
from kettu.headers import ContentType
from kettu.types import Boundary, Charset, MIMEType


MIME_TYPE_REGEX = re.compile(r"^multipart|[-\w.]+/[-\w.\+]+$")

# In bytes. Files included: they are a part of the body.
MAX_BODY_SIZE = 10 * 1024 * 1024

Parser = t.Callable[[t.IO, MIMEType, Charset | Boundary | None], Data]


class LimitedBody(RawIOBase):
    """The body of a request, that can't be read beyond a size.

    The Content-Length is not enough: it can be missing.
    """

    def __init__(self, body: t.IO, max_size: int):
        self.body = body
        self.remaining = max_size

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        # A single byte in excess is enough to know.
        data = self.body.read(min(len(buffer), self.remaining + 1))
        if len(data) > self.remaining:
            raise ContentTooLarge("The body of the request is too large.")
        self.remaining -= len(data)
        buffer[:len(data)] = data
        return len(data)


class BodyParser(dict[MIMEType, Parser]):
    """The parsers of a body, by content type, and what it can contain.

    A body larger than `max_size`, in bytes, is refused. There is no limit if
    it is None.

    The charset is chosen by the client: accepting any codec known to python
    would let it block the server with 'punycode', which is very slow.
    """

    def __init__(
            self,
            *args,
            charsets: t.Iterable[str] = WEB_CHARSETS,
            max_size: int | None = MAX_BODY_SIZE
    ):
        super().__init__(*args)
        self.max_size = max_size
        self.charsets: set[str] = set()
        for charset in charsets:
            self.allow_charset(charset)

    def allow_charset(self, charset: Charset):
        """Accept a charset, under any of its names."""
        try:
            codecs.lookup(charset)
        except LookupError as exc:
            raise ValueError(f"{charset!r} is not a known charset.") from exc
        self.charsets.add(charset_key(charset))

    def register(self, mimetype: str):
        if not MIME_TYPE_REGEX.fullmatch(mimetype):
            raise ValueError(f"{mimetype!r} is not a valid MIME Type.")

        def registration(parser: Parser) -> Parser:
            self[mimetype.lower()] = parser
            return parser

        return registration

    def parse(self, body: t.IO, header: str | ContentType) -> Data:
        if isinstance(header, str):
            header = ContentType.from_string(header)
        parser = self.get(header.mimetype)
        if parser is None:
            raise HTTPError(
                HTTPStatus.BAD_REQUEST,
                f"Unknown content type: {header.mimetype!r}.",
            )
        charset = header.options.get("charset")
        if (
            charset is not None
            and charset_key(charset) not in self.charsets
        ):
            raise HTTPError(
                HTTPStatus.BAD_REQUEST, "Charset is not supported.")
        if self.max_size is not None:
            body = LimitedBody(body, self.max_size)
        try:
            return parser(body, header.mimetype, **header.options)
        except ContentTooLarge as exc:
            raise HTTPError(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE, str(exc)) from exc
        except ValueError as exc:
            raise HTTPError(HTTPStatus.BAD_REQUEST, str(exc)) from exc


# They ignore the parameters of the Content-Type they don't know.
parser = BodyParser()


@parser.register("application/json")
def json_parser(
        body: t.IO,
        mimetype: MIMEType,
        /,
        charset: Charset = "utf-8",
        **options: str
) -> Data:
    data = body.read()
    if not data:
        raise ValueError("The body of the request is empty.")
    try:
        jsondata = orjson.loads(data.decode(charset))
        return Data(json=jsondata)
    except orjson.JSONDecodeError as exc:
        raise ValueError("Unparsable JSON body.") from exc


@parser.register("multipart/form-data")
def multipart_parser(
        body: t.IO,
        mimetype: MIMEType,
        /,
        boundary: Boundary | None = None,
        **options: str
) -> Data:
    if boundary is None:
        raise ValueError("Missing boundary in Content-Type.")
    # Each part can declare its own charset.
    content_parser = Multipart(
        f";boundary={boundary}", charsets=parser.charsets)
    while chunk := body.read(8192):
        content_parser.feed_data(chunk)
    # The only way to know that the body is not truncated.
    content_parser.close()
    return Data(form=content_parser.form)


@parser.register("application/x-www-form-urlencoded")
def urlencoded_parser(
        body: t.IO,
        mimetype: MIMEType,
        /,
        charset: Charset = "utf-8",
        **options: str
) -> Data:
    data = body.read()
    if not data:
        raise ValueError("The body of the request is empty.")
    try:
        form = parse_qsl(
            data.decode(charset), keep_blank_values=True, strict_parsing=True
        )
    except UnicodeDecodeError:
        raise ValueError(f"Failed to decode using charset {charset!r}.")
    return Data(form=form)

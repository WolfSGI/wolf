import codecs
import math
import orjson
import re
import typing as t
from http import HTTPStatus
from io import RawIOBase
from urllib.parse import parse_qsl
from kettu.constants import WEB_CHARSETS
from kettu.parsers.multipart import Multipart, charset_key
from kettu.exceptions import (
    ContentTooLarge, HTTPError, ParsingException)
from kettu.datastructures import Data
from kettu.headers import ContentType
from kettu.types import Boundary, Charset, MIMEType


MIME_TYPE_REGEX = re.compile(r"^multipart|[-\w.]+/[-\w.\+]+$")

# In bytes. Files included: they are a part of the body.
MAX_BODY_SIZE = 10 * 1024 * 1024

TOO_LARGE = "The body of the request is too large."

# It is given the body, the `BodyParser` that calls it, and by name the
# parameters of the Content-Type.
Parser = t.Callable[..., Data]


class LimitedBody(RawIOBase):
    """The body of a request, that can't be read beyond a size.

    Nor beyond its length, if it is known. Some servers would wait for more,
    as long as the connection is open: see the PEP 3333.
    """

    def __init__(
            self,
            body: t.IO,
            max_size: int | None = None,
            length: int | None = None
    ):
        self.body = body
        self.remaining = math.inf if max_size is None else max_size
        self.expected = math.inf if length is None else length
        if length is not None and length > self.remaining:
            raise ContentTooLarge(TOO_LARGE)

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        # A single byte in excess is enough to know.
        size = min(len(buffer), self.remaining + 1, self.expected)
        if not size:
            return 0
        data = self.body.read(size)
        if len(data) > self.remaining:
            raise ContentTooLarge(TOO_LARGE)
        if not data and self.expected != math.inf:
            # The connection was lost, or the client is wrong.
            raise ParsingException("The body of the request is truncated.")
        self.remaining -= len(data)
        self.expected -= len(data)
        buffer[:len(data)] = data
        return len(data)


class BodyParser(dict[MIMEType, Parser]):
    """The parsers of a body, by content type, and what it can contain.

    A body larger than `max_size`, in bytes, is refused. There is no limit if
    it is None.

    The charset is chosen by the client: accepting any codec known to python
    would let it block the server with 'punycode', which is very slow.

    Another one, for an application, starts with the parsers of wolf::

        BodyParser(parser, max_size=200 * 1024 * 1024)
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

    def parse(
            self,
            body: t.IO,
            header: str | ContentType,
            length: int | None = None
    ) -> Data:
        """The data of a body. Without a length, it is read up to its end."""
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
        try:
            body = LimitedBody(body, self.max_size, length)
            return parser(body, self, **header.options)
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
        bodies: BodyParser,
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
        bodies: BodyParser,
        /,
        boundary: Boundary | None = None,
        **options: str
) -> Data:
    if boundary is None:
        raise ValueError("Missing boundary in Content-Type.")
    # as_header quotes the boundary if needed, like '----=_Part_1'.
    content_type = ContentType(
        "multipart/form-data", {"boundary": boundary}).as_header()
    # Each part can declare its own charset.
    content_parser = Multipart(content_type, charsets=bodies.charsets)
    while chunk := body.read(8192):
        content_parser.feed_data(chunk)
    # The only way to know that the body is not truncated.
    content_parser.close()
    return Data(form=content_parser.form)


@parser.register("application/x-www-form-urlencoded")
def urlencoded_parser(
        body: t.IO,
        bodies: BodyParser,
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

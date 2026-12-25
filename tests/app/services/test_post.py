import pytest
from collections import deque
from email import message_from_bytes
from email.header import decode_header, make_header
from io import BytesIO
from unittest.mock import Mock
from webtest.app import TestRequest as EnvironBuilder
from kettu.exceptions import HTTPError
from wolf.app import Application
from wolf.app.response import Response
from wolf.app.services.post import Mailman, PostOffice
from email.mime.multipart import MIMEMultipart


def test_mailman_base():
    mailman = Mailman()
    assert isinstance(mailman, deque)
    assert len(mailman) == 0


def test_mailman_message():
    mailman = Mailman()
    msg = mailman.create_message(
        origin='test@test.com',
        targets=['toto@test.com'],
        subject="My subject",
        text="This is some test"
    )
    assert isinstance(msg, MIMEMultipart)
    assert msg["From"] == 'test@test.com'
    assert msg["To"] == "toto@test.com"
    assert msg["Subject"] == "My subject"
    # Each part has its own charset and encoding.
    assert "Content-Transfer-Encoding" not in msg
    text, = msg.get_payload()
    assert text.get_content_charset() == "utf-8"


@pytest.mark.parametrize("error, status, sent", [
    (None, "200 OK", 1),
    (RuntimeError("A mistake."), "500 Internal Server Error", 0),
    (HTTPError(400), "400 Bad Request", 0),
])
def test_post_office(tmp_path, error, status, sent):
    def view(request):
        request.get(Mailman).post(
            origin='test@test.com',
            targets=['toto@test.com'],
            subject="My subject",
            text="This is some test"
        )
        if error is not None:
            raise error
        return Response(200)

    app = Application(resolver=Mock(resolve=view))
    office = PostOffice(tmp_path / "mail")
    app.use(office)

    start_response = Mock()
    app(EnvironBuilder.blank("/").environ, start_response)
    assert start_response.call_args.args[0] == status
    assert len(office.mailbox) == sent


def test_post_office_failure(tmp_path):
    """The client is told when the messages could not be sent."""
    def view(request):
        request.get(Mailman).post(
            origin='test@test.com',
            targets=['toto@test.com'],
            subject="My subject",
            text="This is some test"
        )
        return Response(200)

    app = Application(resolver=Mock(resolve=view))
    office = PostOffice(tmp_path / "mail")
    office.mailbox.add = Mock(side_effect=OSError("No space left."))
    app.use(office)

    start_response = Mock()
    app(EnvironBuilder.blank("/").environ, start_response)
    assert start_response.call_args.args[0] == "500 Internal Server Error"


def test_mailman_files(tmp_path):
    path = tmp_path / "file.txt"
    path.write_bytes(b"content")
    message = Mailman.create_message(
        origin='test@test.com',
        targets=['toto@test.com'],
        subject="My subject",
        text="This is some test",
        files={
            "path.txt": path, "string.txt": str(path),
            "é\".txt": BytesIO(b"content")
        }
    )
    _, *parts = message.get_payload()
    assert [part.get_filename() for part in parts] == [
        "path.txt", "string.txt", "é\".txt"]
    for part in parts:
        assert part.get_content_disposition() == "attachment"
        assert part.get_payload(decode=True) == b"content"


def test_mailman_unknown_file():
    with pytest.raises(TypeError, match="'b.txt' is a path or a file"):
        Mailman.create_message(
            origin='test@test.com',
            targets=['toto@test.com'],
            subject="My subject",
            text="This is some test",
            files={"a.txt": BytesIO(b"content"), "b.txt": b"content"}
        )


@pytest.mark.parametrize("html, files, expected", (
    (None, None, ("multipart/alternative", ["text/plain"])),
    (None, {}, ("multipart/alternative", ["text/plain"])),
    ("<b>é</b>", None, (
        "multipart/alternative", ["text/plain", "text/html"])),
    (None, {"a.txt": b"content"}, (
        "multipart/mixed", ["text/plain", "application/octet-stream"])),
    ("<b>é</b>", {"a.txt": b"content", "b.txt": b"other"}, (
        "multipart/mixed", [
            ("multipart/alternative", ["text/plain", "text/html"]),
            "application/octet-stream", "application/octet-stream"])),
))
def test_mailman_structure(html, files, expected):
    """The files are not an alternative to the text."""
    def structure(part):
        if not part.is_multipart():
            return part.get_content_type()
        return part.get_content_type(), [
            structure(child) for child in part.get_payload()]

    message = Mailman.create_message(
        origin='test@test.com',
        targets=['toto@test.com', 'titi@test.com'],
        subject="Un sujet accentué",
        text="Du texte accentué",
        html=html,
        files=files and {
            name: BytesIO(data) for name, data in files.items()}
    )
    assert structure(message) == expected

    # The same once it is received.
    received = message_from_bytes(message.as_bytes())
    assert structure(received) == expected
    assert received["From"] == 'test@test.com'
    assert received["To"] == "toto@test.com,titi@test.com"
    assert received["Subject"].isascii()
    assert str(make_header(decode_header(received["Subject"]))) == (
        "Un sujet accentué")
    parts = {part.get_content_type(): part for part in received.walk()}
    text = parts["text/plain"].get_payload(decode=True)
    assert text.decode() == "Du texte accentué"
    if html is not None:
        assert parts["text/html"].get_payload(decode=True).decode() == html
    assert not any(part.defects for part in received.walk())

import pytest
from collections import deque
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
    assert msg.get_charset() == "utf-8"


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

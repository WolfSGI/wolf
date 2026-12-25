from io import IOBase
from typing import Iterable
import structlog
from collections import deque
from pathlib import Path
from contextlib import contextmanager
from collections.abc import Iterator
from email.mime.multipart import MIMEMultipart
from email.mime.application import MIMEApplication
from email.mime.text import MIMEText
from email.message import Message
from mailbox import Maildir
from wolf.app.container import Phase, closing
from wolf.app.pluggability import Installable


logger = structlog.get_logger("wolf.app.services.post")


class Mailman(deque[Message]):

    @staticmethod
    def create_message(
            origin: str,
            targets: Iterable[str],
            subject: str,
            text: str,
            html: str | None = None,
            files: list[str | Path | IOBase] | None = None
    ):
        msg = MIMEMultipart("alternative")
        msg["From"] = origin
        msg["To"] = ",".join(targets)
        msg["Subject"] = subject
        msg.set_charset("utf-8")

        part1 = MIMEText(text, "plain")
        part1.set_charset("utf-8")
        msg.attach(part1)

        if html is not None:
            part2 = MIMEText(html, "html")
            part2.set_charset("utf-8")
            msg.attach(part2)

        if files:
            for name, f in files.items():
                if isinstance(f, str):
                    with open(f, "rb") as fd:
                        part = MIMEApplication(fd.read(), Name=name)
                elif isinstance(f, Path):
                    with f.open("rb") as fd:
                        part = MIMEApplication(fd.read(), Name=name)
                elif isinstance(f, IOBase):
                    part = MIMEApplication(f.read(), Name=name)
                part["Content-Disposition"] = f'attachment; filename="{name}"'
                msg.attach(part)

        return msg

    def post(self, *args, **kwargs):
        msg = self.create_message(*args, **kwargs)
        self.append(msg)


class PostOffice(Installable):
    mailbox: Maildir

    def __init__(self, path: Path):
        self.mailbox = Maildir(path)

    def install(self, application):
        # svcs hides the errors from the services by default: without the
        # flag, the messages would be sent even though the request failed.
        application.services.register_factory(
            Mailman, self.mailer, suppress_context_exit=False)

    @closing(Phase.AFTER_COMMIT)
    @contextmanager
    def mailer(self) -> Iterator[Mailman]:
        mailman = Mailman()
        try:
            yield mailman
        except Exception:
            logger.error('PostOffice is aborting the email sending.')
            raise
        else:
            while mailman:
                message = mailman.popleft()
                self.mailbox.add(message)
        finally:
            mailman.clear()

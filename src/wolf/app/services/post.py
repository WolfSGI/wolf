from io import IOBase
from typing import Iterable
import structlog
from collections import deque
from pathlib import Path
from contextlib import contextmanager
from collections.abc import Iterator, Mapping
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
            files: Mapping[str, str | Path | IOBase] | None = None
    ):
        """A text, its HTML version if any, and the attached files.

        The mail clients show one part of a `multipart/alternative`: it only
        holds the versions of the text. The files are next to it, in a
        `multipart/mixed`.
        """
        msg = MIMEMultipart("mixed" if files else "alternative")
        msg["From"] = origin
        msg["To"] = ",".join(targets)
        msg["Subject"] = subject

        versions = msg
        if files and html is not None:
            versions = MIMEMultipart("alternative")
            msg.attach(versions)

        part1 = MIMEText(text, "plain")
        part1.set_charset("utf-8")
        versions.attach(part1)

        if html is not None:
            part2 = MIMEText(html, "html")
            part2.set_charset("utf-8")
            versions.attach(part2)

        if files:
            for name, f in files.items():
                if isinstance(f, (str, Path)):
                    data = Path(f).read_bytes()
                elif isinstance(f, IOBase):
                    data = f.read()
                else:
                    raise TypeError(
                        f"{name!r} is a path or a file, not {type(f)!r}.")
                part = MIMEApplication(data, Name=name)
                part.add_header(
                    "Content-Disposition", "attachment", filename=name)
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

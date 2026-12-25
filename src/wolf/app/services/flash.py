import typing as t
from http_session import Session
from wolf.app.pluggability import Installable


class Message(t.NamedTuple):
    body: str
    type: str = "info"

    def to_dict(self):
        return self._asdict()


class SessionMessages:

    def __init__(self, session: Session, key: str):
        self.session = session
        self.key = key

    def __iter__(self) -> t.Iterator[Message]:
        if self.key in self.session:
            while self.session[self.key]:
                message = self.session[self.key].pop(0)
                # Before giving it: the loop can be left at any time.
                self.session.save()
                yield Message(**message)

    def add(self, body: str, type: str = "info"):
        if self.key in self.session:
            messages = self.session[self.key]
        else:
            messages = self.session[self.key] = []
        messages.append({"type": type, "body": body})
        self.session.save()


class Flash(Installable):

    def __init__(self, key: str = "flashmessages"):
        self.key = key

    def install(self, application):
        application.services.register_factory(
            SessionMessages,
            lambda svcs_container: self.session_messages(
                svcs_container.get(Session)
            )
        )

    def session_messages(self, session: Session) -> SessionMessages:
        return SessionMessages(session, key=self.key)

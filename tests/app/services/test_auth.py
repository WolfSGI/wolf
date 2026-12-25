import pytest
from authsources.identity import User
from authsources.protocols import Getter
from authsources.source import Source, SourceAction
from http_session import Session
from unittest.mock import Mock
from wolf.app.services.auth import SessionAuthenticator
from wolf.container import Container


class Bob(User):
    id = "bob"


class Get(SourceAction):
    __protocols__ = (Getter,)

    def get(self, uid):
        return Bob() if uid == "bob" else None


@pytest.fixture
def source():
    return Source(
        title="Users", description="", usertype=Bob, actions=(Get,))


def request_of(info):
    services = {Session: {"user": info} if info else {}}
    return Mock(get=services.__getitem__)


def test_identify(source):
    authenticator = SessionAuthenticator(
        user_key="user", sources={"users": source})

    def identify(info):
        return authenticator.identify(request_of(info))

    assert identify(None) is None
    assert identify({"source_id": "users", "user_id": "bob"}).id == "bob"
    assert identify({"source_id": "users", "user_id": "alice"}) is None
    # The session was created with another configuration.
    assert identify({"source_id": "removed", "user_id": "bob"}) is None


def test_same_source_under_two_names(source):
    first, second = Container(one=source), Container(two=source)
    assert first["one"].__uri__ == "one"
    assert second["two"].__uri__ == "two"
    assert not hasattr(source, "__uri__")

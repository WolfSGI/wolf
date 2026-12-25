import pytest
from authsources.identity import User
from authsources.protocols import Challenge, Getter
from authsources.source import Source, SourceAction
from http_session import Session
from unittest.mock import Mock
from wolf.app.services.auth import SessionAuthenticator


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


class Check(SourceAction):
    __protocols__ = (Challenge,)

    def challenge(self, credentials):
        return Bob() if credentials == {"name": "bob"} else None


def test_challenge_names_the_source(source):
    checked = Source(
        title="Users", description="", usertype=Bob, actions=(Check,))
    # The same one, under two names.
    first, second = (
        SessionAuthenticator(
            user_key="user", sources={"other": source, name: checked})
        for name in ("one", "two"))
    name, user = first.challenge(Mock(), {"name": "bob"})
    assert (name, user.id) == ("one", "bob")
    assert second.challenge(Mock(), {"name": "bob"})[0] == "two"
    assert first.challenge(Mock(), {"name": "alice"}) == (None, None)

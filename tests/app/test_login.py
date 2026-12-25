import pytest
from authsources.identity import User
from authsources.protocols import Getter
from authsources.source import Source, SourceAction
from copy import deepcopy
from http_session import Session, Store
from webtest import TestApp
from wolf.app import Application
from wolf.app.middlewares import HTTPSession
from wolf.resolvers.routing import RouteResolver
from wolf.app.response import Response
from wolf.app.services.auth import SessionAuthenticator


class MemoryStore(Store):
    """It fails to delete what it does not have, like the one with files."""

    def __init__(self):
        self.sessions = {}

    def get(self, sid):
        return deepcopy(self.sessions.get(sid, {}))

    def set(self, sid, data):
        self.sessions[sid] = deepcopy(data)

    def delete(self, sid):
        del self.sessions[sid]

    clear = delete


class Bob(User):
    id = "bob"


class Get(SourceAction):
    __protocols__ = (Getter,)

    def get(self, uid):
        return Bob()


@pytest.fixture
def store():
    return MemoryStore()


@pytest.fixture
def client(store):
    authenticator = SessionAuthenticator(user_key="user", sources={
        "users": Source(
            title="Users", description="", usertype=Bob, actions=(Get,))})
    application = Application(
        resolver=RouteResolver(),
        middlewares=(
            HTTPSession(
                store=store, secret="s3cr3t", salt="p3pp3r", secure=False),))
    application.use(authenticator)
    route = application.resolver.router.register

    def name(request):
        user = request.get(User, default=None)
        return user and user.id

    @route("/visit")
    def visit(request):
        request.get(Session)["cart"] = "book"
        return Response.html("")

    @route("/user")
    def user(request):
        return Response.json([name(request), dict(request.get(Session))])

    @route("/login")
    def login(request):
        # The user is looked for before: this one is replaced.
        before = name(request)
        authenticator.remember(request, "users", Bob())
        return Response.json([before, name(request)])

    @route("/logout")
    def logout(request):
        before = name(request)
        authenticator.forget(request)
        return Response.json([before, name(request)])

    return TestApp(application)


def sid(client):
    return client.cookies["sid"].split(".")[0]


def test_login_and_logout(client, store):
    client.get("/visit")
    ids = [sid(client)]

    assert client.get("/login").json == [None, "bob"]
    ids.append(sid(client))
    # What was in the session is kept, under another id only.
    assert list(store.sessions) == [ids[1]]
    name, session = client.get("/user").json
    assert (name, session["cart"]) == ("bob", "book")

    assert client.get("/logout").json == ["bob", None]
    ids.append(sid(client))
    assert store.sessions == {ids[2]: {}}
    assert client.get("/user").json == [None, {}]
    assert len(set(ids)) == 3


def test_login_with_the_cookie_of_someone_else(client, store):
    client.get("/visit")
    cookie = client.cookies["sid"]
    client.get("/login")

    client.reset()
    client.set_cookie("sid", cookie)
    assert client.get("/user").json == [None, {}]


def test_login_without_a_session(client, store):
    assert client.get("/login").json == [None, "bob"]
    assert client.get("/user").json[0] == "bob"


def test_login_with_a_session_that_the_store_lost(client, store):
    client.get("/visit")
    store.sessions.clear()
    assert client.get("/login").json == [None, "bob"]
    assert list(store.sessions) == [sid(client)]

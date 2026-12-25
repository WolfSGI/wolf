import pytest
from http_session import Session
from itsdangerous import TimestampSigner
from kettu.exceptions import HTTPError
from structlog.testing import capture_logs
from unittest.mock import Mock, patch
from wolf.app.middlewares.session import HTTPSession


def test_session_repr_hides_the_secrets():
    middleware = HTTPSession(
        store=Mock(TTL=None), secret="s3cr3t", salt="p3pp3r",
        cookie_name="sid")
    assert "cookie_name='sid'" in repr(middleware)
    assert "s3cr3t" not in repr(middleware)
    assert "p3pp3r" not in repr(middleware)


def session_of(middleware, cookie):
    """The session that a request with this cookie gets."""
    request = Mock(
        cookies={middleware.cookie_name: cookie},
        domain="localhost", root_path="")
    middleware(lambda request: Mock(status=200, cookies={}))(request)
    (type_, session), _ = request.services.register_local_value.call_args
    assert type_ is Session
    return session


def test_session_without_a_salt():
    """Accepted, with a warning: the sessions don't survive a restart."""
    def start(**options):
        return HTTPSession(store=Mock(TTL=None), secret="s3cr3t", **options)

    with capture_logs() as logs:
        first, second = start(), start()
    assert [log["log_level"] for log in logs] == ["warning"] * 2
    cookie = first.manager.sign_id("known")
    assert not session_of(first, cookie).new
    assert session_of(second, cookie).new

    with capture_logs() as logs:
        first, second = start(salt="p3pp3r"), start(salt="p3pp3r")
    assert logs == []
    assert not session_of(second, first.manager.sign_id("known")).new


def test_session_valid_cookie():
    middleware = HTTPSession(
        store=Mock(TTL=None), secret="s3cr3t", salt="p3pp3r")
    session = session_of(middleware, middleware.manager.sign_id("known"))
    assert session.sid == "known"
    assert not session.new


@pytest.mark.parametrize("cookie", (
    "garbage", "known.garbage", "known.date.garbage", "...", "é.é"))
def test_session_invalid_cookie(cookie):
    middleware = HTTPSession(
        store=Mock(TTL=None), secret="s3cr3t", salt="p3pp3r")
    session = session_of(middleware, cookie)
    assert session.new
    assert session.sid not in cookie


def test_session_cookie_of_another_secret():
    middleware = HTTPSession(
        store=Mock(TTL=None), secret="s3cr3t", salt="p3pp3r")
    other = HTTPSession(
        store=Mock(TTL=None), secret="other", salt="p3pp3r")
    assert session_of(middleware, other.manager.sign_id("known")).new


def test_session_expired_cookie():
    middleware = HTTPSession(
        store=Mock(TTL=None), secret="s3cr3t", salt="p3pp3r", TTL=10)
    with patch.object(TimestampSigner, "get_timestamp", return_value=1000):
        cookie = middleware.manager.sign_id("known")
    assert session_of(middleware, cookie).new


@pytest.mark.parametrize(
        "known, save_new_empty, change, status, saved, sent", (
    # A new session is only kept if there is something in it.
    (False, False, False, 200, False, False),
    (False, True, False, 200, True, True),
    (False, False, True, 200, True, True),
    # The cookie of a known one is renewed, since it is read.
    (True, False, False, 200, False, True),
    (True, True, False, 200, False, True),
    (True, False, True, 200, True, True),
    # An error page is a response like any other.
    (False, False, True, 400, True, True),
    (True, False, True, 400, True, True),
    (False, False, False, 400, False, False),
))
def test_session_persistence(
        known, save_new_empty, change, status, saved, sent):
    store = Mock(TTL=None)
    store.get.return_value = {}
    middleware = HTTPSession(
        store=store, secret="s3cr3t", salt="p3pp3r",
        save_new_empty=save_new_empty)

    cookies = None
    if known:
        cookies = {"sid": middleware.manager.sign_id("known")}
    request = Mock(cookies=cookies, domain="localhost", root_path="")

    def handler(request):
        (_, session), _ = request.services.register_local_value.call_args
        session.get("key")
        if change:
            session["key"] = "value"
        return Mock(status=status, cookies={})

    response = middleware(handler)(request)
    assert store.set.called is saved
    assert ("sid" in response.cookies) is sent


def test_session_touch():
    """A session that is only read lasts as long as its cookie."""
    store = Mock(TTL=None)
    store.get.return_value = {"key": "value"}
    middleware = HTTPSession(store=store, secret="s3cr3t", salt="p3pp3r")
    known = {"sid": middleware.manager.sign_id("known")}

    def call(handler, cookies=known, status=200):
        store.reset_mock()
        request = Mock(cookies=cookies, domain="localhost", root_path="")

        def view(request):
            (_, session), _ = request.services.register_local_value.call_args
            handler(session)
            return Mock(status=status, cookies={})

        return "sid" in middleware(view)(request).cookies

    def read(session):
        session.get("key")

    def change(session):
        session["key"] = "other"

    for status in (200, 404):
        assert call(read, status=status)
        store.touch.assert_called_once_with("known")
        store.set.assert_not_called()

    # Not read: the store is not used at all, and the cookie is not renewed.
    assert not call(lambda session: None)
    assert not store.mock_calls

    # The change is saved, which is enough.
    for status in (200, 400):
        assert call(change, status=status)
        store.set.assert_called_once()
        store.touch.assert_not_called()

    # There is nothing to extend for a new one.
    assert not call(read, cookies=None)
    assert not store.mock_calls


def test_session_after_an_error():
    store = Mock(TTL=None)
    store.get.return_value = {}
    middleware = HTTPSession(store=store, secret="s3cr3t", salt="p3pp3r")
    request = Mock(cookies=None, domain="localhost", root_path="")

    def view(request):
        (_, session), _ = request.services.register_local_value.call_args
        session["key"] = "value"
        raise HTTPError(400)

    with pytest.raises(HTTPError):
        middleware(view)(request)
    store.set.assert_not_called()


@pytest.mark.parametrize("store_TTL, options, expected, warned", (
    (3000, {}, 3000, False),
    (3000, {"TTL": 3000}, 3000, False),
    (3000, {"TTL": 60}, 60, True),
    # These sessions never expire in the store.
    (None, {}, 3600, False),
    (0, {}, 3600, False),
    (0, {"TTL": 60}, 60, False),
))
def test_session_lifetime(store_TTL, options, expected, warned):
    with capture_logs() as logs:
        middleware = HTTPSession(
            store=Mock(TTL=store_TTL), secret="s3cr3t", salt="p3pp3r",
            **options)
    assert middleware.TTL == middleware.manager.TTL == expected
    assert [log["log_level"] for log in logs] == ["warning"] * warned


def test_session_store_without_lifetime():
    middleware = HTTPSession(store=object(), secret="s3cr3t", salt="p3pp3r")
    assert middleware.TTL == 3600


@pytest.mark.parametrize("options, expected", (
    ({}, None),
    ({"domain": "example.com"}, "Domain=example.com"),
))
def test_session_cookie_domain(options, expected):
    """Without a domain, the subdomains don't receive the cookie."""
    middleware = HTTPSession(
        store=Mock(TTL=None), secret="s3cr3t", salt="p3pp3r",
        save_new_empty=True, **options)
    request = Mock(cookies=None, domain="www.example.com", root_path="")
    response = middleware(
        lambda request: Mock(status=200, cookies={}))(request)
    attributes = response.cookies["sid"].split("; ")
    domains = [a for a in attributes if a.startswith("Domain=")]
    assert domains == ([expected] if expected else [])

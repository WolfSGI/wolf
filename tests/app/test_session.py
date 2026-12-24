import pytest
from http_session import Session
from itsdangerous import TimestampSigner
from unittest.mock import Mock, patch
from wolf.app.middlewares.session import HTTPSession


def test_session_repr_hides_the_secrets():
    middleware = HTTPSession(
        store=Mock(), secret="s3cr3t", salt="p3pp3r", cookie_name="sid")
    assert "cookie_name='sid'" in repr(middleware)
    assert "s3cr3t" not in repr(middleware)
    assert "p3pp3r" not in repr(middleware)


def session_of(middleware, cookie):
    """The session that a request with this cookie gets."""
    request = Mock(
        cookies={middleware.cookie_name: cookie},
        domain="localhost", root_path="")
    middleware(lambda request: Mock(status=200, cookies={}))(request)
    (type_, session), _ = request.context.register_local_value.call_args
    assert type_ is Session
    return session


def test_session_valid_cookie():
    middleware = HTTPSession(store=Mock(), secret="s3cr3t", salt="p3pp3r")
    session = session_of(middleware, middleware.manager.sign_id("known"))
    assert session.sid == "known"
    assert not session.new


@pytest.mark.parametrize("cookie", (
    "garbage", "known.garbage", "known.date.garbage", "...", "é.é"))
def test_session_invalid_cookie(cookie):
    middleware = HTTPSession(store=Mock(), secret="s3cr3t", salt="p3pp3r")
    session = session_of(middleware, cookie)
    assert session.new
    assert session.sid not in cookie


def test_session_cookie_of_another_secret():
    middleware = HTTPSession(store=Mock(), secret="s3cr3t", salt="p3pp3r")
    other = HTTPSession(store=Mock(), secret="other", salt="p3pp3r")
    assert session_of(middleware, other.manager.sign_id("known")).new


def test_session_expired_cookie():
    middleware = HTTPSession(
        store=Mock(), secret="s3cr3t", salt="p3pp3r", TTL=10)
    with patch.object(TimestampSigner, "get_timestamp", return_value=1000):
        cookie = middleware.manager.sign_id("known")
    assert session_of(middleware, cookie).new

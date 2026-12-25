import pytest
from authsources.identity import User
from kettu.exceptions import HTTPError
from unittest.mock import Mock
from wolf.abc.identity import anonymous
from wolf.app.middlewares.authorization import NoAnonymous, Protected


def call(middleware, path, user=None):
    request = Mock(path=path, root_path="/root")
    request.get = lambda type_, default=None: user
    request.response_cls.redirect = lambda url: f"redirect to {url}"
    try:
        return middleware(lambda request: "OK")(request)
    except HTTPError as exc:
        return exc.status


UNDER_ADMIN = ("/admin", "/admin/", "/admin/users", "/admin//x", "/./admin")
ELSEWHERE = ("/", "/administrator", "/adm", "/public/admin", "/ADMIN")


@pytest.mark.parametrize("user", (None, anonymous))
def test_protected(user):
    middleware = Protected(protected_urls={"/admin"})
    for path in UNDER_ADMIN:
        assert call(middleware, path, user) == 401, path
        assert call(middleware, path, Mock(spec=User)) == "OK", path
    for path in ELSEWHERE:
        assert call(middleware, path, user) == "OK", path


@pytest.mark.parametrize("user", (None, anonymous))
def test_no_anonymous(user):
    middleware = NoAnonymous(allowed_urls={"/admin"})
    for path in UNDER_ADMIN:
        assert call(middleware, path, user) == "OK", path
    for path in ELSEWHERE:
        assert call(middleware, path, user) == 401, path
        assert call(middleware, path, Mock(spec=User)) == "OK", path


def test_login_url():
    protected = Protected(protected_urls={"/admin"}, login_url="/login")
    assert call(protected, "/admin") == "redirect to /root/login"

    no_anonymous = NoAnonymous(login_url="/login")
    assert call(no_anonymous, "/admin") == "redirect to /root/login"
    assert call(no_anonymous, "/login") == "OK"
    assert call(no_anonymous, "/login2") == "redirect to /root/login"

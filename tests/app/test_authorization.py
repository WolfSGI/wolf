import pytest
from authsources.identity import User
from kettu.exceptions import HTTPError
from structlog.testing import capture_logs
from unittest.mock import Mock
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


def test_protected():
    middleware = Protected(protected_urls={"/admin"})
    for path in UNDER_ADMIN:
        assert call(middleware, path) == 401, path
        assert call(middleware, path, Mock(spec=User)) == "OK", path
    for path in ELSEWHERE:
        assert call(middleware, path) == "OK", path


def test_no_anonymous():
    middleware = NoAnonymous(allowed_urls={"/admin"})
    for path in UNDER_ADMIN:
        assert call(middleware, path) == "OK", path
    for path in ELSEWHERE:
        assert call(middleware, path) == 401, path
        assert call(middleware, path, Mock(spec=User)) == "OK", path


def test_login_url():
    protected = Protected(protected_urls={"/admin"}, login_url="/login")
    assert call(protected, "/admin") == "redirect to /root/login"

    no_anonymous = NoAnonymous(login_url="/login")
    assert call(no_anonymous, "/admin") == "redirect to /root/login"
    assert call(no_anonymous, "/login") == "OK"
    assert call(no_anonymous, "/login2") == "redirect to /root/login"


def test_protected_login_in_several_steps():
    """Everything is protected: the login must not redirect to itself."""
    protected = Protected(
        protected_urls={"/", "/login/keys"}, login_url="/login")
    # A protected URL does not close what is under the login page.
    for path in ("/login", "/login/", "/./login", "/login/step1",
                 "/login/step2/confirm", "/login/keys"):
        assert call(protected, path) == "OK", path
    for path in ("/", "/login2", "/loginstep1", "/admin", "/admin/login"):
        assert call(protected, path) == "redirect to /root/login", path
        assert call(protected, path, Mock(spec=User)) == "OK", path


@pytest.mark.parametrize("login_url, is_open", (
    ("/", True), ("///", True), ("/login", False), (None, False)))
def test_protected_warning_when_the_whole_site_is_open(login_url, is_open):
    with capture_logs() as logs:
        protected = Protected(
            protected_urls={"/admin"}, login_url=login_url)
    assert [log["log_level"] for log in logs] == ["warning"] * is_open
    assert (call(protected, "/admin") == "OK") is is_open


def test_several_urls():
    urls = {"/a", "/b/c", "/d/"}
    protected = Protected(protected_urls=urls)
    no_anonymous = NoAnonymous(allowed_urls=urls)
    for path in ("/a", "/a/x/y", "/b/c", "/b/c/d", "/d", "/d/e"):
        assert call(protected, path) == 401, path
        assert call(no_anonymous, path) == "OK", path
    for path in ("/", "/b", "/b/cc", "/c", "/x/a", "/dd"):
        assert call(protected, path) == "OK", path
        assert call(no_anonymous, path) == 401, path


def test_without_urls():
    assert call(Protected(), "/admin") == "OK"
    assert call(NoAnonymous(), "/") == 401


@pytest.mark.parametrize("options, is_open", (
    ({"allowed_urls": {"/"}}, True),
    ({"allowed_urls": {"/login", "///"}}, True),
    ({"allowed_urls": {"/."}}, True),
    ({"login_url": "/"}, True),
    ({"allowed_urls": {"/public"}, "login_url": "/login"}, False),
    # These ones match nothing.
    ({"allowed_urls": {"", "//"}, "login_url": "/login"}, False),
    ({}, False),
))
def test_warning_when_the_whole_site_is_open(options, is_open):
    with capture_logs() as logs:
        middleware = NoAnonymous(**options)
    assert [log["log_level"] for log in logs] == ["warning"] * is_open

    # Once, and not at each request. The access is what the warning says.
    with capture_logs() as logs:
        assert (call(middleware, "/admin") == "OK") is is_open
    assert not logs

import os
import pytest
from html_resources.store import Filestore, Repository
from unittest.mock import Mock
from webtest.app import TestRequest as EnvironBuilder
from wolf.app import Application
from wolf.app.services.resources import ResourceManager


@pytest.fixture
def app(tmp_path):
    (tmp_path / "hello.js").write_text("hello();")
    repository = Repository()
    repository.add(Filestore.from_discovery("my_lib", tmp_path))
    app = Application(resolver=Mock())
    app.use(ResourceManager(repository, "/static"))
    return app


def call(app, path, method="GET", headers=None):
    start_response = Mock()
    environ = EnvironBuilder.blank(
        path, method=method, headers=headers).environ
    # Given by the server: it reads the file.
    environ["wsgi.file_wrapper"] = lambda file, size: [file.read()]
    body = b"".join(app(environ, start_response))
    status, headers = start_response.call_args.args
    return status, dict(headers), body


def test_resources_known_file(app):
    status, headers, body = call(app, "/static/my_lib/hello.js")
    assert status == "200 OK"
    assert headers["content-length"] == "8"
    assert headers["content-type"].startswith("text/javascript")
    assert body == b"hello();"


def test_resources_head(app):
    status, headers, body = call(app, "/static/my_lib/hello.js", "HEAD")
    assert status == "200 OK"
    assert headers["content-length"] == "8"


@pytest.mark.parametrize("path", (
    "/static",
    "/static/",
    "/static/my_lib",
    "/static/my_lib/unknown.js",
    "/static/my_lib/../../secret.txt",
))
def test_resources_unknown_file(app, path):
    status, headers, body = call(app, path)
    assert status == "404 Not Found"
    app.resolver.resolve.assert_not_called()


def test_resources_name_in_utf8(tmp_path):
    (tmp_path / "été.css").write_text("a {}")
    repository = Repository()
    repository.add(Filestore.from_discovery("my_lib", tmp_path))
    app = Application(resolver=Mock())
    app.use(ResourceManager(repository, "/static"))
    status, headers, body = call(app, "/static/my_lib/%C3%A9t%C3%A9.css")
    assert status == "200 OK"
    assert body == b"a {}"


URL = "/static/my_lib/hello.js"
OLD = "Wed, 21 Oct 2015 07:28:00 GMT"
FUTURE = "Fri, 21 Oct 2185 07:28:00 GMT"


def test_resources_cache_headers(app):
    status, headers, body = call(app, URL)
    assert headers["etag"].startswith('W/"')
    assert headers["last-modified"].endswith(" GMT")
    assert headers["cache-control"] == "no-cache"
    # HEAD tells the same.
    assert call(app, URL, "HEAD") == (status, headers, b"")


@pytest.mark.parametrize("method", ("GET", "HEAD"))
@pytest.mark.parametrize("sent, received", (
    ("If-None-Match", "etag"),
    ("If-Modified-Since", "last-modified"),
))
def test_resources_not_modified(app, method, sent, received):
    _, known, _ = call(app, URL)
    status, headers, body = call(app, URL, method, {sent: known[received]})
    assert status == "304 Not Modified"
    assert body == b""
    assert headers == {
        name: known[name]
        for name in ("etag", "last-modified", "cache-control")
    }


@pytest.mark.parametrize("etag, date, expected", (
    ('W/"other"', None, 200),
    ('"other", *', None, 304),
    (None, OLD, 200),
    (None, FUTURE, 304),
    (None, "not a date", 200),
    # The date is ignored if there is an etag.
    ('W/"other"', FUTURE, 200),
    ("*", OLD, 304),
    ("*", "not a date", 304),
))
def test_resources_conditions(app, etag, date, expected):
    sent = {"If-None-Match": etag, "If-Modified-Since": date}
    status, headers, body = call(app, URL, headers={
        name: value for name, value in sent.items() if value})
    assert int(status[:3]) == expected
    assert body == (b"hello();" if expected == 200 else b"")


@pytest.mark.parametrize("method, headers, expected", (
    ("GET", {"If-Match": "*"}, 200),
    ("GET", {"If-Match": '"other"'}, 412),
    ("GET", {"If-Unmodified-Since": FUTURE}, 200),
    ("GET", {"If-Unmodified-Since": OLD}, 412),
    ("HEAD", {"If-Unmodified-Since": OLD}, 412),
    # 304 is only for GET and HEAD.
    ("POST", {"If-None-Match": "*"}, 412),
))
def test_resources_precondition_failed(app, method, headers, expected):
    status, received, body = call(app, URL, method, headers)
    assert int(status[:3]) == expected
    # A cache must not keep the error.
    assert ("cache-control" in received) is (expected == 200)
    assert ("etag" in received) is (expected == 200)


def test_resources_part(app):
    _, known, _ = call(app, URL)
    asked = {"Range": "bytes=5-", "If-Range": known["last-modified"]}
    status, headers, body = call(app, URL, headers=asked)
    assert status == "206 Partial Content"
    assert body == b"();"
    assert headers == known | {
        "content-length": "3", "content-range": "bytes 5-7/8"}

    # The conditions come first.
    asked["If-None-Match"] = known["etag"]
    assert call(app, URL, headers=asked)[0] == "304 Not Modified"
    asked["If-Match"] = '"other"'
    assert call(app, URL, headers=asked)[0] == "412 Precondition Failed"

    # Weak: the client has to use the date.
    status, _, body = call(app, URL, headers={
        "Range": "bytes=5-", "If-Range": known["etag"]})
    assert (status, body) == ("200 OK", b"hello();")


@pytest.mark.parametrize("content", (b"hello world();", b"HELLO();"))
def test_resources_changed_file(app, tmp_path, content):
    """The application is still running."""
    _, known, _ = call(app, URL)
    path = tmp_path / "hello.js"
    before = path.stat().st_mtime_ns
    path.write_bytes(content)
    # Later, but within the same second for If-Modified-Since.
    os.utime(path, ns=(before + 1000, before + 1000))
    status, headers, body = call(
        app, URL, headers={"If-None-Match": known["etag"]})
    assert status == "200 OK"
    assert headers["etag"] != known["etag"]
    assert headers["content-length"] == str(len(content))
    assert body == content


def test_resources_unknown_file_is_not_cached(app):
    status, headers, body = call(
        app, "/static/my_lib/unknown.js", headers={"If-None-Match": "*"})
    assert status == "404 Not Found"
    assert "etag" not in headers
    assert "cache-control" not in headers


def test_resources_cache_control(app, tmp_path):
    repository = Repository()
    repository.add(Filestore.from_discovery("my_lib", tmp_path))
    app.use(ResourceManager(
        repository, "/cached", cache_control="max-age=3600"))
    status, headers, body = call(app, "/cached/my_lib/hello.js")
    assert headers["cache-control"] == "max-age=3600"


def test_resources_from_a_package(tmp_path, monkeypatch):
    static = tmp_path / "my_package" / "static"
    static.mkdir(parents=True)
    (tmp_path / "my_package" / "__init__.py").touch()
    (static / "style.css").write_text("a {}")
    monkeypatch.syspath_prepend(tmp_path)
    repository = Repository()
    repository.add(
        Filestore.from_package_directory("my_lib", "my_package:static"))
    app = Application(resolver=Mock())
    app.use(ResourceManager(repository, "/static"))

    url = "/static/my_lib/style.css"
    status, headers, body = call(app, url)
    assert (status, body) == ("200 OK", b"a {}")
    status, _, body = call(
        app, url, headers={"If-None-Match": headers["etag"]})
    assert (status, body) == ("304 Not Modified", b"")

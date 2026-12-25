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


def call(app, path, method="GET"):
    start_response = Mock()
    environ = EnvironBuilder.blank(path, method=method).environ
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

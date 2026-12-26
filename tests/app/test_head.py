import pytest
from pathlib import Path
from unittest.mock import Mock
from webtest.app import TestRequest as EnvironBuilder
from wolf.resolvers import APIView
from wolf.resolvers.routing import Router
from wolf.resolvers.typed_router import TypedRouter
from kettu.exceptions import HTTPError
from wolf.app import Application
from wolf.resolvers.routing import RouteResolver
from wolf.app.response import FileWrapperResponse, Response


@pytest.fixture
def app():
    return Application(resolver=RouteResolver())


def call(app, method, path="/"):
    start_response = Mock()
    environ = EnvironBuilder.blank(path, method=method).environ
    result = app(environ, start_response)
    body = b"".join(result)
    if hasattr(result, "close"):
        result.close()
    status, headers = start_response.call_args.args
    return int(status[:3]), dict(headers), body


def empty_view(request):
    return Response(200)


def test_head_uses_the_view_for_get(app):
    methods = []

    @app.resolver.router.register("/")
    def view(request):
        methods.append(request.method)
        return Response(200, body="content", headers={"X-Name": "value"})

    status, headers, body = call(app, "GET")
    assert (status, body) == (200, b"content")
    assert call(app, "HEAD") == (status, headers, b"")
    # The view can know.
    assert methods == ["GET", "HEAD"]


def test_head_with_its_own_view(app):
    @app.resolver.router.register("/")
    class API(APIView):
        def GET(self, request):
            return Response(200, body="content")

        def HEAD(self, request):
            return Response(200, headers={"X-Name": "head"})

    assert call(app, "HEAD") == (200, {"x-name": "head"}, b"")


def test_head_without_get(app):
    app.resolver.router.register("/", methods=["POST"])(empty_view)
    status, headers, body = call(app, "HEAD")
    assert (status, headers["allow"], body) == (405, "POST", b"")
    assert call(app, "HEAD", "/unknown")[0] == 404


def test_head_refused_by_a_requirement(app):
    class Accepts:
        error = HTTPError(406)

        def matches(self, value):
            return False

    app.resolver.router.register(
        "/", requirements={"request": Accepts()})(empty_view)
    assert call(app, "HEAD")[0] == call(app, "GET")[0] == 406


def test_head_closes_the_response(app):
    finished = []

    def not_read():
        raise AssertionError
        yield

    @app.resolver.router.register("/")
    def view(request):
        response = Response(200, body=not_read())
        response.add_finisher(finished.append)
        return response

    assert call(app, "HEAD") == (200, {}, b"")
    assert len(finished) == 1


def test_head_does_not_open_the_file(app, tmp_path, monkeypatch):
    path = tmp_path / "file.txt"
    path.write_text("content")
    monkeypatch.setattr(Path, "open", Mock(side_effect=AssertionError))
    app.resolver.router.register("/")(
        lambda request: FileWrapperResponse(path, headers={"X-Name": "a"}))
    assert call(app, "HEAD") == (
        200,
        {"x-name": "a", "accept-ranges": "bytes", "content-length": "7"},
        b"")


def test_head_most_specific_context():
    """The GET of a class wins over the HEAD of its parent."""
    class Page: ...
    class HomePage(Page): ...

    router = TypedRouter()
    router.add(Page, "/", "HEAD", "page")
    router.add(HomePage, "/", "GET", "home")
    assert router.match(HomePage(), "/", "HEAD").component == "home"
    assert router.match(Page(), "/", "HEAD").component == "page"


def test_head_only():
    # The other methods don't fall back on GET.
    router = Router()
    router.add("/", "GET", "view")
    assert router.get("/", "HEAD").component == "view"
    assert router.get("/", "OPTIONS") is None
    assert router.get("/", "POST") is None

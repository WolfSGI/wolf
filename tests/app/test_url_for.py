import pytest
from webtest.app import TestRequest as EnvironBuilder
from wolf.abc.resolvers.traversing import PublicationRoot
from wolf.app import Application
from wolf.app.nodes import Mapping
from wolf.app.resolvers import (
    RouteResolver, TrajectResolver, TraversingResolver)
from wolf.app.response import Response


class Folder:
    pass


def get_url(app, path="/"):
    """What a view answers, with the application under a prefix."""
    environ = EnvironBuilder.blank(f"/prefix{path}").environ
    return b"".join(
        Mapping({"/prefix": app})(environ, lambda *args: None)).decode()


def test_url_for_a_route():
    app = Application(resolver=RouteResolver())

    # A variable can have any name.
    @app.resolver.router.register("/tag/{self}", name="tag")
    def view(request):
        return Response(200, body=request.url_for("tag", self="a b", page=2))

    assert get_url(app, "/tag/any") == (
        "http://localhost/prefix/tag/a%20b?page=2")


def test_url_for_a_context():
    app = Application(resolver=TrajectResolver())

    @app.resolver.contexts.register(Application, "/folders/{id}")
    def get_folder(request, root, *, id) -> Folder:
        return Folder()

    @app.resolver.views.register(Folder, "/", name="view")
    def view(request, *, context):
        return Response(200, body=" ".join((
            request.url_for(context, "view"),
            request.url_for(
                request.get(Application), "view", target=Folder(), id=2))))

    assert get_url(app, "/folders/1") == (
        "http://localhost/prefix/folders/1 http://localhost/prefix/folders/2")


def test_url_for_an_unknown_route():
    app = Application(resolver=RouteResolver())

    @app.resolver.router.register("/")
    def view(request):
        with pytest.raises(LookupError, match="unknown"):
            request.url_for("unknown")
        return Response(200, body="checked")

    assert get_url(app) == "checked"


def test_url_for_with_a_traversing():
    # It has no names to search for.
    app = Application(resolver=TraversingResolver())

    @app.resolver.views.register(object, "/")
    def view(request, *, context):
        with pytest.raises(NotImplementedError):
            request.url_for(context, "view")
        return Response(200, body="checked")

    app.services.register_value(PublicationRoot, PublicationRoot())
    assert get_url(app) == "checked"

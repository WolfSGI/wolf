import pytest
from unittest.mock import Mock
from webtest.app import TestRequest as EnvironBuilder
from wolf.resolvers.traject import ContextNotFound, ContextRegistry
from wolf.app import Application
from wolf.resolvers.traject import TrajectResolver
from wolf.app.response import Response


class Folder:
    pass


class Document:
    pass


def get_folder(request, root, *, folder_id) -> Folder:
    return {"1": Folder(), "2": None}[folder_id]


def get_document(request, folder, *, name) -> Document | None:
    return Document() if name == "known" else None


def view(request, *, context):
    return Response(200, body=type(context.__wrapped__).__name__)


@pytest.fixture
def resolver():
    resolver = TrajectResolver()
    resolver.contexts.register(object, "/folders/{folder_id}")(get_folder)
    resolver.contexts.register(Folder, "/{name}")(get_document)
    for cls in (Folder, Document):
        resolver.views.register(cls, "/")(view)
    return resolver


@pytest.mark.parametrize("path, status", (
    ("/folders/1", "200 OK"),
    ("/folders/1/known", "200 OK"),
    # The factory returned None.
    ("/folders/2", "404 Not Found"),
    ("/folders/2/known", "404 Not Found"),
    ("/folders/1/unknown", "404 Not Found"),
    # No factory at all.
    ("/other", "404 Not Found"),
    # A KeyError in the factory is a mistake.
    ("/folders/3", "500 Internal Server Error"),
))
def test_context_not_found(resolver, path, status):
    start_response = Mock()
    app = Application(resolver=resolver)
    b"".join(app(EnvironBuilder.blank(path).environ, start_response))
    assert start_response.call_args.args[0] == status


def test_context_not_found_without_partial():
    # It is still a LookupError.
    with pytest.raises(LookupError) as exc:
        ContextRegistry().resolve(object(), "/unknown", "GET", None)
    assert exc.type is ContextNotFound
    assert exc.value.args == ("/unknown",)

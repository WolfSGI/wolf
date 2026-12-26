import pytest
from wolf.resolvers.routing import Router
from wolf.resolvers.traject import ContextRegistry, ViewRegistry


class Folder:
    pass


class Document:
    pass


def index(request, context):
    return "index"


def edit(request, context):
    return "edit"


def history(request, context):
    return "history"


def get_folder(request, root, *, name) -> Folder:
    return Folder()


def get_document(request, root, *, name) -> Document:
    return Document()


@pytest.fixture
def index_views():
    views = ViewRegistry()
    views.register(Folder, "/", name="index")(index)
    return views


@pytest.fixture
def edit_views():
    views = ViewRegistry()
    views.register(Folder, "/edit", name="edit")(edit)
    return views


def view_of(views, context, path):
    matched = views.match(context, path, "GET")
    return matched and matched.component


def test_register_takes_the_arguments_of_a_router():
    """In the same order, after the class."""
    def shout(handler):
        return lambda *args, **kwargs: handler(*args, **kwargs).upper()

    arguments = "/", ["POST"], (shout,)
    router, views = Router(), ViewRegistry()
    router.register(*arguments)(index)
    views.register(Folder, *arguments)(index)
    for found in (
            router.get("/", "POST"), views.match(Folder(), "/", "POST")):
        assert found.component(None, context=None) == "INDEX"
    assert views.match(Folder(), "/", "GET") is None


def test_view_registry_or(index_views, edit_views):
    merged = index_views | edit_views
    assert type(merged) is ViewRegistry
    assert view_of(merged, Folder(), "/") is index
    assert view_of(merged, Folder(), "/edit") is edit
    assert merged.route_for(Folder(), "edit") == "/edit"


def test_view_registry_or_keeps_the_operands(index_views, edit_views):
    merged = index_views | edit_views
    merged.register(Folder, "/history")(history)
    for path in ("/edit", "/history"):
        assert view_of(index_views, Folder(), path) is None
    for path in ("/", "/history"):
        assert view_of(edit_views, Folder(), path) is None


def test_view_registry_or_different_classes(index_views):
    documents = ViewRegistry()
    documents.register(Document, "/")(edit)
    merged = index_views | documents
    assert view_of(merged, Folder(), "/") is index
    assert view_of(merged, Document(), "/") is edit

    merged.register(Folder, "/history")(history)
    merged.register(Document, "/history")(history)
    assert view_of(index_views, Folder(), "/history") is None
    assert view_of(documents, Document(), "/history") is None


def test_view_registry_or_conflict(index_views):
    with pytest.raises(ValueError):
        index_views | index_views


def test_view_registry_ior(index_views, edit_views):
    views = index_views
    views |= edit_views
    assert views is index_views
    assert view_of(views, Folder(), "/") is index
    assert view_of(views, Folder(), "/edit") is edit


def test_view_registry_ior_keeps_the_right_operand(index_views, edit_views):
    views = ViewRegistry()
    views |= index_views
    views |= edit_views
    assert view_of(views, Folder(), "/edit") is edit
    assert view_of(index_views, Folder(), "/edit") is None


@pytest.fixture
def folders():
    contexts = ContextRegistry()
    contexts.register(object, "/folders/{name}")(get_folder)
    return contexts


@pytest.fixture
def documents():
    contexts = ContextRegistry()
    contexts.register(Folder, "/documents/{name}")(get_document)
    return contexts


def test_context_registry_or(folders, documents):
    merged = folders | documents
    assert type(merged) is ContextRegistry
    found, rest = merged.resolve(
        object(), "/folders/a/documents/b", "GET", None)
    assert isinstance(found, Document)
    assert rest == ""
    assert merged.reverse(Document, object).lstrip("/") == (
        "folders/{name}/documents/{name}")


def test_context_registry_or_keeps_the_operands(folders, documents):
    folders | documents
    with pytest.raises(LookupError):
        folders.resolve(object(), "/folders/a/documents/b", "GET", None)
    with pytest.raises(LookupError):
        folders.reverse(Document, object)
    with pytest.raises(LookupError):
        documents.reverse(Folder, object)


def test_context_registry_ior(folders, documents):
    contexts = folders
    contexts |= documents
    assert contexts is folders
    found, rest = contexts.resolve(
        object(), "/folders/a/documents/b", "GET", None)
    assert isinstance(found, Document)
    assert contexts.reverse(Document, object).lstrip("/") == (
        "folders/{name}/documents/{name}")


def test_view_registry_route_for(index_views):

    class SubFolder(Folder):
        pass

    index_views.register(Folder, "/tag/{name}", name="tag")(index)
    index_views.register(SubFolder, "/sub", name="index")(index)

    assert index_views.route_for(Folder(), "index") == "/"
    assert index_views.route_for(SubFolder(), "index") == "/sub"
    # The routes of the parent are used too.
    assert index_views.route_for(SubFolder(), "tag", name="a b") == (
        "/tag/a%20b")
    assert index_views.route_for(Folder(), "unknown") is None
    assert index_views.route_for(Document(), "index") is None

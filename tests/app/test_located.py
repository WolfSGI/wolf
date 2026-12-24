from types import SimpleNamespace
from wolf.abc.resolvers import Located
from wolf.abc.resolvers.traject import ContextRegistry
from wolf.abc.resolvers.traversing import Publisher
from wolf.app.resolvers.traject import TrajectResolver


class Folder(dict):
    pass


class Document:
    pass


def get_folder(request, root, *, folder_id) -> Folder:
    return request.folder


def get_document(request, root, *, name) -> Document:
    return request.folder[name]


def test_located_wrapped_object_is_untouched():
    document = Document()
    located = Located(document, parent=None, path="/doc", id="doc")
    assert (located.__path__, located.__id__) == ("/doc", "doc")
    assert vars(document) == {}

    # The other attributes still belong to the object.
    located.title = "Title"
    assert vars(document) == {"title": "Title"}


def test_located_same_object_twice():
    document = Document()
    first = Located(document, parent="a", path="/a", id="a")
    second = Located(document, parent="b", path="/b", id="b")
    assert (first.__parent__, first.__path__, first.__id__) == (
        "a", "/a", "a")
    assert (second.__parent__, second.__path__, second.__id__) == (
        "b", "/b", "b")


def test_located_object_without_attributes():
    located = Located("text", parent=None, path="/text")
    assert located == "text"
    assert located.__path__ == "/text"
    assert located.__id__ is None


def test_located_ignores_attributes_of_object():
    # Such as those saved in a database by a previous version.
    document = Document()
    document.__path__ = "/old"
    document.__id__ = "old"
    located = Located(document, parent=None, path="/new")
    assert (located.__path__, located.__id__) == ("/new", None)


def test_located_by_traversing():
    document = Document()
    root = Folder(folder=Folder(doc=document))
    leaf, view_path = Publisher().publish(
        SimpleNamespace(path="/folder/doc/edit"), root)

    assert view_path == "edit"
    assert leaf.__wrapped__ is document
    assert (leaf.__path__, leaf.__id__) == ("/folder/doc", "doc")
    parent = leaf.__parent__
    assert type(parent) is Located
    assert (parent.__path__, parent.__id__) == ("/folder", "folder")
    assert parent.__parent__ is root
    assert vars(document) == vars(root["folder"]) == {}


def test_located_by_traject():
    contexts = ContextRegistry()
    contexts.register(object, "/folders/{folder_id}")(get_folder)
    contexts.register(Folder, "/documents/{name}")(get_document)
    document = Document()
    request = SimpleNamespace(folder=Folder(doc=document))
    root = object()

    leaf, view_path = contexts.resolve(
        root, "/folders/1/documents/doc", "GET", request, partial=True)
    assert leaf.__wrapped__ is document
    assert leaf.__path__ == "/folders/1/documents/doc"
    assert leaf.__parent__.__path__ == "/folders/1"
    assert leaf.__parent__.__parent__ is root
    assert vars(document) == vars(request.folder) == {}


def test_located_path_for():
    resolver = TrajectResolver()
    resolver.views.register(Document, "/edit", name="edit")(
        lambda request, *, context: "edit")
    folder = Located(Folder(), parent=None, path="/folders/1")
    document = Located(Document(), parent=folder, path="/documents/doc")
    assert resolver.path_for(
        document, "edit") == "/folders/1/documents/doc/edit"

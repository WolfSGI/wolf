import operator
import pytest
import typing as t
from wolf.resolvers.traject import ContextRegistry, paths


@pytest.mark.parametrize("path, expected", (
    ("/", [("/", "")]),
    ("/a", [("/a", "")]),
    ("/a/b/c", [("/a/b/c", ""), ("/a/b", "/c"), ("/a", "/b/c")]),
    ("/é//b/", [("/é/b", ""), ("/é", "/b")]),
    ("a/b", [("a/b", ""), ("a", "/b")]),
))
def test_paths(path, expected):
    assert list(paths(path)) == expected


def test_reverse_with_several_roots():
    """A root that leads nowhere does not hide the way to the other one."""
    class Root: ...
    class Folder: ...
    class Document: ...

    def get_folder(request, root, *, name) -> Folder: ...
    def get_document(request, root, *, uid) -> Document: ...

    contexts = ContextRegistry()
    contexts.register(Root, "/folder/{name}")(get_folder)
    contexts.register(Folder, "/{uid}")(get_document)
    # Many of them: the order in which they are tried changes.
    for number in range(20):
        contexts.register(type(f"Other{number}", (), {}), "/{uid}")(
            get_document)

    assert contexts.reverse(Document, Root) == "//folder/{name}/{uid}"
    with pytest.raises(LookupError, match="No path found."):
        contexts.reverse(Document, Document.__class__)


class Root: ...
class Content: ...
class Folder(Content): ...
class Document(Content): ...
class Report(Document): ...


def factory(cls):
    """A factory that announces a class, or anything else."""
    def get(request, parent, **variables): ...
    get.__annotations__["return"] = cls
    return get


@pytest.fixture
def contexts():
    contexts = ContextRegistry()
    contexts.register(Root, "/folders/{folder}")(factory(Folder))
    contexts.register(Folder, "/documents/{document}")(factory(Document))
    return contexts


def test_reverse_uses_the_fewest_steps(contexts):
    assert contexts.reverse(Document, Root) == (
        "//folders/{folder}/documents/{document}")
    contexts.register(Root, "/any/{document}")(factory(Document))
    contexts.register(Root, "/late/{document}")(factory(Document))
    assert contexts.reverse(Document, Root) == "//any/{document}"
    assert contexts.reverse(Document, Folder) == "//documents/{document}"


def test_reverse_uses_the_closest_parent(contexts):
    contexts.register(object, "/object/{uid}")(factory(Report))
    contexts.register(Content, "/content/{uid}")(factory(Report))
    assert contexts.reverse(Report, Folder) == "//content/{uid}"
    contexts.register(Folder, "/folder/{uid}")(factory(Report))
    assert contexts.reverse(Report, Folder) == "//folder/{uid}"
    assert contexts.reverse(Report, Document) == "//content/{uid}"


def test_reverse_to_a_child_of_the_announced_class(contexts):
    assert contexts.reverse(Report, Folder) == "//documents/{document}"
    # What announces the class itself is preferred, even if it is further.
    contexts.register(Document, "/reports/{report}")(factory(Report))
    assert contexts.reverse(Report, Folder) == (
        "//documents/{document}/reports/{report}")
    # A parent of the announced class is something else.
    with pytest.raises(LookupError, match="No path found"):
        contexts.reverse(Content, Root)


@pytest.mark.parametrize("annotation", (
    Folder | Document, Folder | Document | None, t.Union[Document, Folder],
    t.Optional[t.Union[Folder, Document]]))
def test_reverse_with_a_union(annotation):
    contexts = ContextRegistry()
    contexts.register(Root, "/{uid}")(factory(annotation))
    contexts.register(Folder, "/reports/{report}")(factory(Report))
    assert contexts.reverse(Folder, Root) == "//{uid}"
    assert contexts.reverse(Document, Root) == "//{uid}"
    assert contexts.reverse(Report, Root) == "//{uid}/reports/{report}"


def test_reverse_with_annotations_as_text():
    def wrapper(factory):
        return lambda *args, **variables: factory(*args, **variables)

    def get_text(request: "Root", parent, *, uid) -> "Folder | Document": ...
    def get_unknown(request, parent, *, uid) -> "Unknown": ...  # noqa: F821

    contexts = ContextRegistry()
    contexts.register(Root, "/{uid}")(get_text)
    contexts.register(Folder, "/wrapped/{uid}", pipeline=[wrapper])(get_text)
    assert contexts.reverse(Folder, Root) == "//{uid}"
    assert contexts.reverse(Document, Folder) == "//wrapped/{uid}"

    with pytest.raises(NameError, match="Unknown"):
        contexts.register(Root, "/unknown/{uid}")(get_unknown)
    # Nothing was registered.
    assert list(contexts[Root]) == ["/{uid}"]


def test_reverse_with_a_cycle(contexts):
    contexts.register(Content, "/parts/{part}")(factory(Content))
    contexts.register(Folder, "/folders/{sub}")(factory(Folder))
    assert contexts.reverse(Folder, Folder) == "//folders/{sub}"
    assert contexts.reverse(Content, Document) == "//parts/{part}"


def test_get_route_follows_the_registrations(contexts):
    route = contexts.get_route(Document, Root)
    assert contexts.get_route(Document, Root) is route
    contexts.register(Root, "/any/{document}")(factory(Document))
    assert contexts.get_route(Document, Root).url == "//any/{document}"


@pytest.mark.parametrize("merge", (operator.or_, operator.ior))
def test_get_route_follows_the_merges(contexts, merge):
    other = ContextRegistry()
    other.register(Root, "/any/{document}")(factory(Document))
    route, other_route = (
        registry.get_route(Document, Root) for registry in (contexts, other))

    merged = merge(contexts, other)
    assert merged.get_route(Document, Root).url == "//any/{document}"
    assert (contexts.get_route(Document, Root) is route) is (
        merged is not contexts)

    # The operands and the result have nothing in common.
    merged.register(Folder, "/reports/{report}")(factory(Report))
    assert other.get_route(Document, Root) is other_route
    with pytest.raises(LookupError):
        other.get_route(Report, Folder)

import pytest
from wolf.abc.resolvers.traject import ContextRegistry, paths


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

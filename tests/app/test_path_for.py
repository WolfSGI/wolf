from wolf.app.resolvers.routing import RouteResolver
from wolf.app.resolvers.traject import TrajectResolver


class Folder:
    pass


class Document:
    pass


def view(request, *, context=None):
    return "view"


def get_folder(request, root, *, folder_id) -> Folder:
    return Folder()


def get_document(request, root, *, name) -> Document:
    return Document()


def test_route_resolver_path_for():
    resolver = RouteResolver()
    resolver.router.register("/tag/{name}", name="tag")(view)
    assert resolver.path_for("tag", name="a b", page=2) == "/tag/a%20b?page=2"
    assert resolver.path_for("unknown") is None


def test_traject_resolver_path_for():
    resolver = TrajectResolver()
    resolver.contexts.register(object, "/folders/{folder_id}")(get_folder)
    resolver.contexts.register(Folder, "/documents/{name}")(get_document)
    resolver.views.register(Folder, "/", name="view")(view)
    resolver.views.register(Document, "/edit", name="edit")(view)

    root = object()
    assert resolver.path_for(
        root, "view", target=Folder(), folder_id=1) == "/folders/1"
    assert resolver.path_for(
        root, "edit", target=Document(), folder_id=1, name="a b"
    ) == "/folders/1/documents/a%20b/edit"

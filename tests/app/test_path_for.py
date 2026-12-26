import pytest
from wolf.resolvers import Located
from wolf.resolvers.routing import RouteResolver
from wolf.resolvers.traject import TrajectResolver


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


@pytest.fixture
def resolver():
    resolver = TrajectResolver()
    resolver.contexts.register(object, "/folders/{folder_id}")(get_folder)
    resolver.contexts.register(Folder, "/documents/{name}")(get_document)
    resolver.views.register(Folder, "/", name="view")(view)
    resolver.views.register(Folder, "/page/{number}", name="page")(view)
    resolver.views.register(Document, "/", name="view")(view)
    return resolver


@pytest.fixture
def locate(resolver):
    root = object()
    return lambda path: resolver.contexts.resolve(root, path, "GET", None)[0]


def test_traject_path_for_the_source(resolver, locate):
    folder = locate("/folders/1")
    assert resolver.path_for(folder, "view") == "/folders/1"
    assert resolver.path_for(folder, "view", target=folder) == "/folders/1"
    assert resolver.path_for(folder, "page", number=2) == "/folders/1/page/2"
    assert resolver.path_for(folder, "view", sort="a") == "/folders/1/?sort=a"
    with pytest.raises(KeyError, match="number"):
        resolver.path_for(folder, "page")


@pytest.mark.parametrize("folder_id, encoded", (
    ("a b?c#d", "a%20b%3Fc%23d"),
    ("100%", "100%25"),
    # The name really is "%20": it is not a space that was already encoded.
    ("%20", "%2520"),
    ("été", "%C3%A9t%C3%A9"),
))
def test_traject_path_for_encodes_the_context(
        resolver, locate, folder_id, encoded):
    folder = locate(f"/folders/{folder_id}")
    document = locate(f"/folders/{folder_id}/documents/{folder_id}")
    assert folder.__path__ == f"/folders/{folder_id}"

    url = f"/folders/{encoded}"
    assert resolver.path_for(folder, "view") == url
    assert resolver.path_for(
        folder, "view", target=Document(), name=folder_id
    ) == f"{url}/documents/{encoded}"
    # Next to a document, then inside a given parent.
    assert resolver.path_for(document, "view") == f"{url}/documents/{encoded}"
    assert resolver.path_for(
        document, "view", target=Document(), name="b"
    ) == f"{url}/documents/b"
    assert resolver.path_for(
        document, "view", target=Document(), parent=folder, name="b"
    ) == f"{url}/documents/b"


def test_traject_path_for_a_child(resolver, locate):
    folder = locate("/folders/1")
    assert resolver.path_for(
        folder, "view", target=Document(), name="a"
    ) == "/folders/1/documents/a"
    # The same if it is located.
    assert resolver.path_for(
        folder, "view", target=locate("/folders/1/documents/a"), name="a"
    ) == "/folders/1/documents/a"


def test_traject_path_for_the_same_class(resolver, locate):
    folder = locate("/folders/1")
    assert resolver.path_for(
        folder, "view", target=Folder(), folder_id=2) == "/folders/2"
    assert resolver.path_for(
        folder, "page", target=Folder(), folder_id=2, number=3
    ) == "/folders/2/page/3"
    assert resolver.path_for(
        folder, "view", target=locate("/folders/2")) == "/folders/2"

    # The parent is located too.
    document = locate("/folders/1/documents/a")
    assert resolver.path_for(
        document, "view", target=Document(), name="b"
    ) == "/folders/1/documents/b"

    with pytest.raises(LookupError, match="not located"):
        resolver.path_for(Folder(), "view", target=Folder(), folder_id=2)


def test_traject_path_for_a_nested_class(resolver, locate):
    """A folder of a folder: the parent has the same class too."""
    def get_subfolder(request, folder, *, sub_id) -> Folder:
        return Folder()

    resolver.contexts.register(Folder, "/sub/{sub_id}")(get_subfolder)
    folder = locate("/folders/1/sub/2")
    assert type(folder.__parent__) is Located
    assert resolver.path_for(
        folder, "view", target=Folder(), sub_id=3) == "/folders/1/sub/3"


def test_traject_path_for_unknown_view(resolver, locate):
    folder = locate("/folders/1")
    for target in (None, Folder(), Document()):
        with pytest.raises(LookupError, match="No view is named 'veiw'"):
            resolver.path_for(
                folder, "veiw", target=target, folder_id=2, name="a")


@pytest.mark.parametrize("variable", ("sub_id", "folder_id"))
def test_traject_path_for_with_a_parent(resolver, variable):
    """Both routes lead to a folder, even with the same variable."""
    class App: ...

    def get_subfolder(request, folder, **variables) -> Folder:
        return Folder()

    resolver.contexts.register(App, "/root/{folder_id}")(get_folder)
    resolver.contexts.register(
        Folder, f"/sub/{{{variable}}}")(get_subfolder)

    app = App()
    folder, _ = resolver.contexts.resolve(app, "/root/1", "GET", None)
    child, _ = resolver.contexts.resolve(app, "/root/1/sub/2", "GET", None)

    # Without a parent, this is a sibling.
    assert resolver.path_for(
        folder, "view", target=Folder(), folder_id=2) == "/root/2"
    # Inside the source.
    assert resolver.path_for(
        folder, "view", target=Folder(), parent=folder, **{variable: 2}
    ) == "/root/1/sub/2"
    assert resolver.path_for(
        folder, "page", target=Folder(), parent=folder, number=3,
        **{variable: 2}
    ) == "/root/1/sub/2/page/3"
    # Elsewhere: the source does not matter, even if it is the target.
    for target in (Folder(), child):
        assert resolver.path_for(
            child, "view", target=target, parent=app, folder_id=5
        ) == "/root/5"
        assert resolver.path_for(
            app, "view", target=target, parent=child, **{variable: 3}
        ) == "/root/1/sub/2/sub/3"


def test_traject_path_for_with_a_wrong_parent():
    class App: ...

    resolver = TrajectResolver()
    resolver.contexts.register(App, "/folders/{folder_id}")(get_folder)
    resolver.views.register(Folder, "/", name="view")(view)
    folder, _ = resolver.contexts.resolve(App(), "/folders/1", "GET", None)
    with pytest.raises(TypeError, match="give both"):
        resolver.path_for(folder, "view", parent=folder)
    with pytest.raises(LookupError, match="No path found from .*Document"):
        resolver.path_for(
            folder, "view", target=Folder(), parent=Document(), folder_id=2)


class Commentable:
    pass


class Article(Commentable):
    pass


class Section(Commentable):
    pass


class Comment(Commentable):
    pass


class Site:
    pass


def get_section(request, site, *, section_id) -> Section:
    return Section()


def get_article(request, section, *, article_id) -> Article:
    return Article()


def get_comment(request, parent, *, comment_id) -> Comment:
    return Comment()


@pytest.fixture
def site():
    """The same factory of comments is used at every level."""
    resolver = TrajectResolver()
    resolver.contexts.register(Site, "/sections/{section_id}")(get_section)
    resolver.contexts.register(Section, "/articles/{article_id}")(get_article)
    resolver.contexts.register(
        Commentable, "/comments/{comment_id}")(get_comment)
    resolver.views.register(object, "/", name="view")(view)
    return resolver


@pytest.mark.parametrize("path", (
    "/sections/1", "/sections/1/articles/2", "/sections/1/comments/3"))
def test_traject_path_for_a_shared_factory(site, path):
    parent, _ = site.contexts.resolve(Site(), path, "GET", None)
    expected = f"{path}/comments/9"
    assert site.path_for(
        parent, "view", target=Comment(), parent=parent, comment_id=9
    ) == expected

    # The URL leads back to where it was made for.
    found, _ = site.contexts.resolve(Site(), expected, "GET", None)
    assert isinstance(found, Comment)
    assert found.__parent__.__path__ == path
    assert site.path_for(found, "view") == expected

    if not isinstance(parent, Comment):
        # Otherwise, without a parent, the target is a sibling.
        assert site.path_for(
            parent, "view", target=Comment(), comment_id=9) == expected


def test_traject_path_for_a_shared_factory_from_the_root(site):
    # The shortest path: only a parent can tell that it is in an article.
    assert site.path_for(
        Site(), "view", target=Comment(), section_id=1, comment_id=9
    ) == "/sections/1/comments/9"
    with pytest.raises(LookupError, match="No path found from .*Site"):
        site.path_for(Site(), "view", target=Folder())

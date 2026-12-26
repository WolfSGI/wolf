import operator
import pytest
from wolf.resolvers import APIView
from wolf.resolvers.routing import Router
from wolf.resolvers.traject import ContextRegistry, ViewRegistry


class IsJSON:
    def matches(self, value):
        return value == "json"


IS_JSON = IsJSON()
merges = pytest.mark.parametrize("merge", (operator.or_, operator.ior))


class Folder:
    pass


class SubFolder(Folder):
    pass


def view(request, context=None):
    return "view"


def other_view(request, context=None):
    return "other"


def get_folder(request, root) -> Folder:
    return Folder()


def get_other_folder(request, root) -> Folder:
    return Folder()


def wrapper(handler):
    return lambda *args, **kwargs: handler(*args, **kwargs)


def router_with(component, **options):
    router = Router()
    router.register("/", **options)(component)
    return router


@pytest.mark.parametrize("options", (
    {},
    {"priority": 1},
    {"requirements": {"format": IS_JSON}},
    {"methods": ["POST", "GET"]},
))
def test_conflict(options):
    router = router_with(view, **options)
    with pytest.raises(ValueError, match="GET '/' already has"):
        router.register("/", **{**options, "methods": ["GET"]})(other_view)
    assert [route.component for route in router["/"]["GET"]] == [view]


def test_conflict_of_the_same_view():
    """Even if a pipeline, or a class, gives another callable each time."""
    class View(APIView):
        def GET(self, request):
            return "view"

    for component, options in (
            (view, {}), (view, {"pipeline": (wrapper,)}), (View, {})):
        router = router_with(component, **options)
        with pytest.raises(ValueError):
            router.register("/", **options)(component)


@pytest.mark.parametrize("options", (
    {"methods": ["POST"]},
    {"methods": ["HEAD"]},
    {"priority": 1},
    {"requirements": {"format": IS_JSON}},
))
@merges
def test_no_conflict(merge, options):
    router = router_with(view)
    router.register("/", **options)(other_view)
    assert merge(router_with(view), router_with(other_view, **options)) == (
        router)


@merges
def test_conflict_when_merging(merge):
    router, other = router_with(view), router_with(other_view)
    other.register("/other")(other_view)
    with pytest.raises(ValueError, match="GET '/' already has"):
        merge(router, other)
    assert list(router) == ["/"]
    assert router.get("/", "GET").component is view


def test_conflict_of_contexts_and_views():
    contexts, views = ContextRegistry(), ViewRegistry()
    contexts.register(object, "/folder")(get_folder)
    with pytest.raises(ValueError):
        contexts.register(object, "/folder")(get_other_folder)

    views.register(Folder, "/")(view)
    with pytest.raises(ValueError):
        views.register(Folder, "/")(other_view)
    # The view of a more specific class.
    views.register(SubFolder, "/")(other_view)
    assert views.match(Folder(), "/", "GET").component is view
    assert views.match(SubFolder(), "/", "GET").component is other_view

    others = ViewRegistry()
    others.register(Folder, "/")(other_view)
    with pytest.raises(ValueError):
        views | others

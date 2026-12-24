import operator
import pytest
from types import SimpleNamespace
from wolf.abc.resolvers.consumers import (
    NOT_FOUND, BaseConsumer, ConsumerRegistry, base_consumers)
from wolf.abc.resolvers.traject import ContextRegistry, ViewRegistry
from wolf.abc.resolvers.routing import Router
from wolf.abc.resolvers.traversing import Publisher
from wolf.app.resolvers.routing import RouteResolver
from wolf.app.resolvers.traject import TrajectResolver
from wolf.app.resolvers.traversing import TraversingResolver


merges = pytest.mark.parametrize("merge", (operator.or_, operator.ior))


class Folder:
    def __init__(self, **attributes):
        vars(self).update(attributes)


def view(request, *, context=None):
    return "view"


def other_view(request, *, context=None):
    return "other"


def get_folder(request, root, *, name) -> Folder:
    return Folder(name=name)


class AttributeConsumer(BaseConsumer):
    """Finds the attributes, that the default one ignores."""

    def resolve(self, obj, name, request):
        return getattr(obj, name, NOT_FOUND)


def publish(publisher, path):
    root = Folder(child=Folder())
    found, unconsumed = publisher.publish(SimpleNamespace(path=path), root)
    return found is not root


@merges
def test_route_resolver_merging(merge):
    shared = Router()
    shared.register("/", name="index")(view)
    resolver = RouteResolver(router=shared)
    other = RouteResolver()
    other.router.register("/other", name="other")(other_view)

    merged = merge(resolver, other)
    assert merged.router.get("/", "GET").component is view
    assert merged.router.get("/other", "GET").component is other_view
    assert merged.path_for("other") == "/other"
    # The router of the module, and the other resolver.
    assert list(shared) == ["/"]
    assert list(other.router) == ["/other"]


@merges
def test_traject_resolver_merging(merge):
    contexts, views = ContextRegistry(), ViewRegistry()
    views.register(Folder, "/", name="view")(view)
    resolver = TrajectResolver(contexts=contexts, views=views)
    other = TrajectResolver()
    other.contexts.register(object, "/folders/{name}")(get_folder)
    other.views.register(Folder, "/other", name="other")(other_view)

    merged = merge(resolver, other)
    assert merged.views.match(Folder(), "/", "GET").component is view
    assert merged.path_for(
        object(), "other", target=Folder(), name="a") == "/folders/a/other"
    assert not contexts
    assert views.match(Folder(), "/other", "GET") is None


@merges
def test_traversing_resolver_merging(merge):
    views = ViewRegistry()
    views.register(Folder, "/", name="view")(view)
    resolver = TraversingResolver(views=views)
    consumers = ConsumerRegistry()
    consumers.register((Folder,), name="attribute")(AttributeConsumer)
    other = TraversingResolver(publisher=Publisher(consumers))
    other.views.register(Folder, "/other", name="other")(other_view)
    assert not publish(resolver.publisher, "/child")

    merged = merge(resolver, other)
    assert publish(merged.publisher, "/child")
    assert merged.views.match(Folder(), "/", "GET").component is view
    assert merged.views.match(
        Folder(), "/other", "GET").component is other_view
    # Neither the shared consumers nor the views of the module.
    assert len(base_consumers) == 1
    assert not publish(Publisher(), "/child")
    assert views.match(Folder(), "/other", "GET") is None


@merges
def test_publisher_merging(merge):
    consumers = ConsumerRegistry()
    consumers.register((Folder,), name="attribute")(AttributeConsumer)
    merged = merge(Publisher(), Publisher(consumers))
    assert publish(merged, "/child")
    assert len(merged.consumers) == 2
    assert (len(base_consumers), len(consumers)) == (1, 1)


@pytest.mark.parametrize("cls", (
    RouteResolver, TrajectResolver, TraversingResolver, Publisher))
def test_resolver_merging_identity(cls):
    left, right = cls(), cls()
    assert left | right is not left
    same = left
    left |= right
    assert left is same

    class Custom(cls):
        pass

    assert type(Custom() | right) is Custom


@merges
def test_resolver_merging_another_type(merge):
    resolvers = (
        RouteResolver(), TrajectResolver(), TraversingResolver(), Publisher())
    for left in resolvers:
        for right in resolvers:
            if left is not right:
                with pytest.raises(TypeError):
                    merge(left, right)


def test_resolver_merging_failure_changes_nothing():
    resolver, other = TrajectResolver(), TrajectResolver()
    other.contexts.register(object, "/folders/{name}")(get_folder)
    resolver.views.register(Folder, "/a", name="same")(view)
    other.views.register(Folder, "/b", name="same")(view)
    # The name is already used, for another path.
    with pytest.raises(NameError):
        resolver |= other
    assert not resolver.contexts

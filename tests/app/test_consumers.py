from collections import deque
from wolf.abc.resolvers.consumers import (
    NOT_FOUND, BaseConsumer, ConsumerRegistry, ItemConsumer, base_consumers)


class Folder(dict):
    pass


class FolderConsumer(BaseConsumer):

    def resolve(self, obj, name, request):
        return NOT_FOUND


class FirstConsumer(FolderConsumer):
    pass


def consumers_of(registry, obj):
    return [type(consumer) for consumer in registry.consumers_for(obj)]


def test_consumers_order():
    registry = ConsumerRegistry()
    registry.register((object,), name="last", order=999)(ItemConsumer)
    registry.register((Folder,), name="folder", order=2)(FolderConsumer)
    registry.register((dict,), name="first", order=1)(FirstConsumer)
    assert consumers_of(registry, Folder()) == [
        FirstConsumer, FolderConsumer, ItemConsumer]
    assert consumers_of(registry, {}) == [FirstConsumer, ItemConsumer]
    assert consumers_of(registry, []) == [ItemConsumer]


def test_base_consumers_item():
    root = Folder(documents=Folder())
    consumer, = base_consumers.consumers_for(root)

    found, obj, stack = consumer(None, root, deque(["documents", "view"]))
    assert found
    assert obj is not root
    assert obj.__path__ == "/documents"
    assert list(stack) == ["view"]

    found, obj, stack = consumer(None, root, deque(["unknown"]))
    assert not found
    assert obj is root
    assert list(stack) == ["unknown"]

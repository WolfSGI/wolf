import re
import typing as t
from collections import deque
from dataclasses import dataclass, field
from wolf.abc.request import RequestProtocol
from . import URIResolver, located_path
from .consumers import ConsumerRegistry, base_consumers
from .consumers import BaseConsumer
from .traject import ViewRegistry


class PublicationRoot:
    pass


class Publisher:
    """A publisher using model and view lookup components.
    """
    def __init__(self, consumers: ConsumerRegistry = base_consumers):
        self.consumers = consumers

    def publish(
            self, request: RequestProtocol, obj: PublicationRoot
    ) -> tuple[t.Any, str]:
        # The server already decoded this path. Decoded twice, it could reach
        # an object that the middlewares did not see: '/%61dmin' is not under
        # '/admin' for them.
        stack = deque(re.split(r'/+', request.path.strip('/')))
        unconsumed = stack.copy()
        while unconsumed:
            for consumer in self.consumers.consumers_for(obj):
                any_consumed, obj, unconsumed = consumer(
                    request, obj, unconsumed)
                if any_consumed:
                    break
            else:
                # nothing could be consumed
                return obj, '/'.join(unconsumed)
        return obj, '/'.join(unconsumed)

    def __or__(self, other: "Publisher") -> "Publisher":
        if not isinstance(other, Publisher):
            return NotImplemented
        return self.__class__(self.consumers | other.consumers)

    def __ior__(self, other: "Publisher") -> "Publisher":
        if not isinstance(other, Publisher):
            return NotImplemented
        # A new one: the publishers share `base_consumers` by default.
        self.consumers = self.consumers | other.consumers
        return self


@dataclass(kw_only=True, repr=False)
class TraversingResolver(URIResolver):

    publisher: Publisher = field(default_factory=Publisher)
    views: ViewRegistry = field(default_factory=ViewRegistry)

    def resolve(self, request):
        root = request.get(PublicationRoot)
        leaf, view_path = self.publisher.publish(request, root)

        return self.views.call(request, leaf, view_path)

    def path_for(self, context: object, name: str, /, **namespace) -> str:
        """The URL of a view of an object. The other variables are its query.

        The object is either the root or located, as the context of a view is.
        The consumers are free to look for an object by any name: nothing
        tells where one is, until it was traversed. A view that knows it, as a
        folder knows its content, can locate it::

            child = Located(folder[id], parent=folder, path=f"/{id}", id=id)
            request.url_for(child, "view")

        Without it, the object is taken for the root.
        """
        view_path = self.views.route_for(context, name, **namespace)
        if view_path is None:
            raise LookupError(
                f"No view is named {name!r} for {context.__class__!r}.")
        path = located_path(context)
        if path and view_path == "/":
            return path
        return path + view_path

    def __or__(self, other: "TraversingResolver") -> "TraversingResolver":
        if not isinstance(other, TraversingResolver):
            return NotImplemented
        return self.__class__(
            publisher=self.publisher | other.publisher,
            views=self.views | other.views
        )

    def __ior__(self, other: "TraversingResolver") -> "TraversingResolver":
        if not isinstance(other, TraversingResolver):
            return NotImplemented
        # New ones: the current publisher and views may be shared.
        self.publisher, self.views = (
            self.publisher | other.publisher, self.views | other.views)
        return self


__all__ = [
    "PublicationRoot",
    "Publisher",
    "ConsumerRegistry",
    "BaseConsumer",
    "base_consumers",
    "TraversingResolver",
]

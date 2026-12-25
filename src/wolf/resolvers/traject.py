import structlog
import typing as t
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from inspect import signature, _empty as empty, isclass
from autorouting.url import RouteURL
from kettu.exceptions import HTTPError
from wolf.abc.request import RequestProtocol
from wolf.abc.response import ResponseProtocol
from wolf.app import Application
from signature_registries.typed import TypedSet
from . import Extra, Located, Params, URIResolver, located_path
from .routing import routing_error
from .typed_router import TypedRouter


logger = structlog.get_logger("wolf.resolvers.traject")


C = t.TypeVar("C")
Factory = t.Callable[[RequestProtocol, t.Any, Mapping[str, t.Any]], C]


class ContextNotFound(LookupError):
    """There is no object for this path.

    Another `LookupError` is a mistake in a factory.
    """


def paths(path: str) -> t.Iterator[tuple[str, str]]:
    """The path, then its parents, each one with what remains after it."""
    root = PurePosixPath(path)
    whole = str(root)
    yield whole, ""
    for parent in root.parents[:-1]:
        stub = str(parent)
        yield stub, whole[len(stub):]


class Node:

    def __init__(self, cls, path):
        self.cls = cls
        self.path = path

    def __hash__(self):
        return hash(self.cls)

    def __eq__(self, other):
        if isinstance(other, Node):
            return self.cls == other.cls and self.path == other.path
        elif isclass(other):
            return other == self.cls
        raise TypeError(
            f"Cannot establish equality between {self!r} and {other!r}")

    def __repr__(self):
        return f"{self.cls} -> {self.path}"


class ViewRegistry(TypedRouter):
    """The views of the contexts, by class."""

    def call(
            self, request: RequestProtocol, context: t.Any, path: str
    ) -> ResponseProtocol:
        """Answer with the view of a context, for what remains of the path."""
        if not path.startswith('/'):
            path = f'/{path}'

        extra = request.get(Extra)
        extra['request'] = request
        view = self.match(context, path, request.method, extra=extra)
        if view is None:
            groups = self.get_groups(context, path)
            raise routing_error(groups, request.method, extra)

        params = request.get(Params)
        params.update(view.params)
        request.route = view
        return view.component(request, context=context)


class ContextRegistry(TypedRouter):
    __slots__ = ("_reverse",)

    def __init__(self):
        self._reverse: TypedSet[t.Any, Node] = TypedSet()
        super().__init__()

    def add(
            self,
            root: type[t.Any],
            path: str,
            method,
            factory: Factory,
            **kwargs
    ) -> None:
        sig = signature(factory)
        if sig.return_annotation is empty:
            raise TypeError("Factories need to specify a return type.")
        self[root].add(path, method, factory, **kwargs)
        self._reverse.add(sig.return_annotation, Node(root, path))

    def resolve(
        self,
        root: t.Any,
        path: str,
        method: str,
        request: RequestProtocol,
        partial: bool = None,
    ) -> t.Tuple[t.Any, str]:
        matchers = tuple(self.lookup(root.__class__))
        for stub, branch in paths(path):
            for matcher in matchers:
                found = matcher.get(stub, method)
                if found:
                    obj = found.component(request, root, **found.params)
                    if obj is None:
                        raise ContextNotFound(stub)
                    located = Located(obj, parent=root, path=stub)
                    if not branch:
                        return located, ""
                    return self.resolve(
                        located, branch, method, request, partial=partial
                    )
        if partial:
            return root, path
        raise ContextNotFound(path)

    def reverse(self, node1, node2):
        path_list = [[node1]]
        path_index = 0

        # To keep track of previously visited nodes
        previous_nodes = {node1}

        while path_index < len(path_list):
            current_path = path_list[path_index]
            last_node = current_path[-1]
            # Nothing leads to a root: the search goes on elsewhere.
            next_nodes = self._reverse.get(last_node, ())

            # Search goal node
            for candidate in next_nodes:
                if candidate == node2:
                    current_path.append(candidate)
                    resolved = "/"
                    for node in reversed(current_path[1:]):
                        resolved += node.path
                    return resolved

            # Add new paths
            for next_node in next_nodes:
                if next_node not in previous_nodes:
                    new_path = current_path[:]
                    new_path.append(next_node)
                    path_list.append(new_path)
                    # To avoid backtracking
                    previous_nodes.add(next_node)
            # Continue to next path in list
            path_index += 1
        # No path is found
        raise LookupError(f"No path found from {node2!r} to {node1!r}.")

    def __ior__(self, other: "ContextRegistry"):
        new: ContextRegistry = super().__ior__(other)
        new._reverse |= other._reverse
        return new


class PathFragment(str):

    def __new__(cls, value: str):
        return super().__new__(cls, str(value).strip('/'))

    def __truediv__(self, other: str):
        if not other or other == '/':
            return self
        return PathFragment('/'.join((self, other.lstrip('/'))))


@dataclass(kw_only=True, repr=False)
class TrajectResolver(URIResolver):

    contexts: ContextRegistry = field(default_factory=ContextRegistry)
    views: ViewRegistry = field(default_factory=ViewRegistry)

    def resolve(self, request):
        app = request.get(Application)
        try:
            leaf, view_path = self.contexts.resolve(
                app, request.path, 'GET', request, partial=True
            )
        except ContextNotFound as exc:
            raise HTTPError(404) from exc

        return self.views.call(request, leaf, view_path)

    def path_for(
            self,
            source: object,
            name: str,
            /,
            target: object | None = None,
            parent: object | None = None,
            **namespace
    ) -> str:
        """The URL of a view of the target, or of the source without a target.

        The variables are those of the contexts, from the source to the
        target, then those of the view. The others are put in the query.

        A target of the same class as the source is a sibling: the variables
        start from their parent. If it was located, it has its own path.

        The parent tells where the target is, when this is not enough: a
        folder can be next to the source, or inside it. The variables then
        start from this parent, which is either located or the root.
        """
        if parent is not None:
            if target is None:
                raise TypeError("A parent is the one of a target: give both.")
            start = parent
        elif target is None or target is source:
            target = start = source
        elif target.__class__ is not source.__class__:
            start = source
        elif type(target) is Located:
            start = target
        elif type(source) is Located:
            start = source.__parent__
        else:
            raise LookupError(
                f"No path found: {source!r} and {target!r} are not located.")

        root_path = PathFragment(located_path(start))
        factory_path = ''
        if parent is not None or start is not target:
            traversal_path = self.contexts.reverse(
                target.__class__, start.__class__)
            factory_path, namespace = RouteURL.from_path(
                traversal_path).resolve(namespace, qstring=False)

        view_path = self.views.route_for(target, name, **namespace)
        if view_path is None:
            raise LookupError(
                f"No view is named {name!r} for {target.__class__!r}.")
        return '/' + (root_path / factory_path / view_path)

    def __or__(self, other: "TrajectResolver") -> "TrajectResolver":
        if not isinstance(other, TrajectResolver):
            return NotImplemented
        return self.__class__(
            contexts=self.contexts | other.contexts,
            views=self.views | other.views
        )

    def __ior__(self, other: "TrajectResolver") -> "TrajectResolver":
        if not isinstance(other, TrajectResolver):
            return NotImplemented
        # New ones: the current registries may be shared.
        self.contexts, self.views = (
            self.contexts | other.contexts, self.views | other.views)
        return self


__all__ = [
    "ContextNotFound",
    "Factory",
    "ViewRegistry",
    "ContextRegistry",
    "TrajectResolver",
]

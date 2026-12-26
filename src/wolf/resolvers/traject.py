import typing as t
from collections import deque
from collections.abc import Mapping
from dataclasses import dataclass, field
from inspect import signature, _empty as empty, isclass
from types import UnionType
from autorouting.url import RouteURL
from html_resources.store import normalize
from kettu.exceptions import HTTPError
from wolf.abc.request import RequestProtocol
from wolf.abc.response import ResponseProtocol
from wolf.app import Application
from signature_registries import TypedValue
from . import Extra, Located, Params, URIResolver, located_path
from .routing import routing_error
from .typed_router import TypedRouter


C = t.TypeVar("C")
Factory = t.Callable[[RequestProtocol, t.Any, Mapping[str, t.Any]], C]


class ContextNotFound(LookupError):
    """There is no object for this path.

    Another `LookupError` is a mistake in a factory.
    """


def paths(path: str) -> t.Iterator[tuple[str, str]]:
    """The path, then its parents, each one with what remains after it."""
    path = normalize(path)
    yield path, ""
    stub = path.rpartition("/")[0]
    while stub:
        yield stub, path[len(stub):]
        stub = stub.rpartition("/")[0]


def announced_classes(annotation: t.Any) -> list[type[t.Any]]:
    """What a factory says that it returns: several classes in a union."""
    if t.get_origin(annotation) in (t.Union, UnionType):
        return [cls for cls in t.get_args(annotation) if isclass(cls)]
    return [annotation] if isclass(annotation) else []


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
    """The factories of the contexts, by the class they start from.

    They are also the steps of a graph, from a class to those that a factory
    announces. The URLs are found in it.
    """
    __slots__ = ("_steps", "_routes")

    def __init__(self):
        # For each class, the path and the announced class of its factories.
        self._steps: TypedValue[t.Any, list[tuple[str, type]]] = TypedValue()
        # What `get_route` found, by start and target.
        self._routes: dict[tuple[type, type], RouteURL] = {}
        super().__init__()

    def _add_steps(
            self, root: type[t.Any], steps: t.Iterable[tuple[str, type]]):
        self._steps.setdefault(root, []).extend(steps)
        # A new dict, after the steps: a thread that is still searching in the
        # former ones writes its result in the former dict.
        self._routes = {}

    def add(
            self,
            root: type[t.Any],
            path: str,
            method,
            factory: Factory,
            **kwargs
    ) -> None:
        # The annotations may be written as text, or made so by
        # `from __future__ import annotations`.
        sig = signature(factory, eval_str=True)
        if sig.return_annotation is empty:
            raise TypeError("Factories need to specify a return type.")
        self[root].add(path, method, factory, **kwargs)
        self._add_steps(root, [
            (path, cls) for cls in announced_classes(sig.return_annotation)])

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

    def reverse(self, target: type[t.Any], start: type[t.Any]) -> str:
        """The path from a class to another one, through the factories.

        As in `resolve`, a class has the factories of its parents. The path
        with the fewest steps is used, then the one of the closest parent,
        then the first registered.

        A factory that announces a parent of the target can lead to it, if
        none announces the target itself.
        """
        found = {}
        to_visit = deque([(start, "/")])
        while to_visit:
            current, path = to_visit.popleft()
            for steps in self._steps.lookup(current):
                for step, cls in steps:
                    if cls not in found:
                        found[cls] = path + step
                        to_visit.append((cls, found[cls]))

        for cls in target.__mro__:
            if cls in found:
                return found[cls]
        raise LookupError(f"No path found from {start!r} to {target!r}.")

    def get_route(self, target: type[t.Any], start: type[t.Any]) -> RouteURL:
        """What makes the URLs from a class to another one, found once."""
        routes = self._routes
        route = routes.get((start, target))
        if route is None:
            route = RouteURL.from_path(self.reverse(target, start))
            routes[start, target] = route
        return route

    def __ior__(self, other: "ContextRegistry"):
        new: ContextRegistry = super().__ior__(other)
        for root, steps in other._steps.items():
            new._add_steps(root, steps)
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
            route = self.contexts.get_route(
                target.__class__, start.__class__)
            factory_path, namespace = route.resolve(namespace, qstring=False)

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

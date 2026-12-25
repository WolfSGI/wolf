import structlog
from dataclasses import dataclass, field
from autorouting.url import RouteURL
from kettu.exceptions import HTTPError
from wolf.app import Application
from wolf.abc.resolvers import URIResolver
from wolf.abc.resolvers.routing import routing_error
from wolf.abc.resolvers.traject import (
    ContextNotFound, ContextRegistry, ViewRegistry)
from wolf.abc.resolvers import Located, Params, Extra


logger = structlog.get_logger("wolf.app.resolvers")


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

        if not view_path.startswith('/'):
            view_path = f'/{view_path}'

        extra = request.get(Extra)
        extra['request'] = request
        view = self.views.match(
            leaf, view_path, request.method, extra=extra
        )
        if view is None:
            groups = self.views.get_groups(leaf, view_path)
            raise routing_error(groups, request.method, extra)

        params = request.get(Params)
        params |= view.params
        request.route = view
        return view.component(request, context=leaf)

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

        root_path = PathFragment(
            start.__path__ if type(start) is Located else '/')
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

from dataclasses import dataclass, field
from wolf.abc.resolvers import URIResolver, Params, Extra
from wolf.abc.resolvers.routing import MatchedRoute, routing_error
from wolf.abc.resolvers.traject import ViewRegistry
from wolf.abc.resolvers.traversing import Publisher, PublicationRoot


@dataclass(kw_only=True, repr=False)
class TraversingResolver(URIResolver):

    publisher: Publisher = field(default_factory=Publisher)
    views: ViewRegistry = field(default_factory=ViewRegistry)

    def resolve(self, request):
        root = request.get(PublicationRoot)
        leaf, view_path = self.publisher.publish(request, root)

        if not view_path.startswith('/'):
            view_path = f'/{view_path}'

        extra = request.get(Extra)
        extra['request'] = request
        view = self.views.match(
            leaf, view_path, request.method, extra=extra
        )
        if view is None:
            raise routing_error(
                self.views.get_mismatches(
                    leaf, view_path, request.method, extra=extra),
                request.method)

        params = request.get(Params)
        params.update(view.params)
        request.context.register_local_value(MatchedRoute, view)
        return view.component(request, context=leaf)

    def path_for(self, *args, **kwargs):
        raise NotImplementedError("Unavailable for Traversing")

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

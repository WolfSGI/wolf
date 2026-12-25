from dataclasses import dataclass, field
from wolf.abc.resolvers import (
    URIResolver, Params, Extra, located_path)
from wolf.abc.resolvers.routing import routing_error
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
            groups = self.views.get_groups(leaf, view_path)
            raise routing_error(groups, request.method, extra)

        params = request.get(Params)
        params.update(view.params)
        request.route = view
        return view.component(request, context=leaf)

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

import inspect
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from types import FunctionType
from typing import Sequence, Any, get_args
from autorouting import Router as BaseRouter, MatchedRoute, RouteGroup
from kettu.exceptions import HTTPError
from kettu.types import HTTPMethod, HTTPMethods
from wolf.pipeline import Wrapper, chain_wrap
from . import APIView, Extra, Params, URIResolver


METHODS = frozenset(get_args(HTTPMethod))
MatchedRoute  # Exposed.


def get_endpoints(
        view: FunctionType | type,
        methods: HTTPMethods | None = None
) -> Iterator[tuple[Callable, HTTPMethods]]:
    """The callables of a view, with the HTTP methods they answer to."""
    if isinstance(view, type) and issubclass(view, APIView):
        if methods is not None:
            raise AttributeError(
                "Registration of APIView does not accept methods.")
        for name, func in inspect.getmembers(view(), inspect.ismethod):
            if name in METHODS:
                yield func, [name]
        return

    if isinstance(view, type):
        endpoint = view()
        if not callable(endpoint):
            raise AttributeError(
                f"Instance of {view!r} needs to be callable.")
    elif isinstance(view, FunctionType):
        endpoint = view
    else:
        raise TypeError(
            f"A view is a function or a class, not {view!r}.")

    if methods is None:
        methods = ["GET"]
    elif unknown := set(methods) - METHODS:
        raise ValueError(
            f"Unknown HTTP method(s): {', '.join(sorted(unknown))}")
    yield endpoint, methods


def routing_error(
        groups: Iterable[RouteGroup | None],
        method: HTTPMethod,
        extra: dict | None = None
) -> HTTPError:
    """The error to raise when there is no route in what a path has.

    There is a group for each of the routers that were tried.

    A requirement can have an `error` attribute: a `HTTPError` that tells what
    its refusal means, such as a 406. It is used if nothing else prevents the
    route from being used: the client could not do anything about it.
    """
    allowed = {}
    for group in filter(None, groups):
        for name in group:
            allowed[name] = None
            if name == "GET":
                allowed["HEAD"] = None
        routes = [*group.get(method, ())]
        if method == "HEAD":
            routes.extend(group.get("GET", ()))
        for route in routes:
            unmet = route.get_unmet_requirements(extra)
            errors = [
                getattr(requirement, "error", None)
                for requirement in unmet.values()]
            if errors and None not in errors:
                # Another one: the requirement is shared by the requests.
                error = errors[0]
                return HTTPError(error.status, error.body, error.headers)

    if allowed and method not in allowed:
        return HTTPError(405, headers={"Allow": ", ".join(allowed)})
    return HTTPError(404)


class Router(BaseRouter):
    """The routes of an application, by HTTP method.

    A HEAD is answered by the route for GET, unless it has its own.

    Several routes can share a path and a method, if their requirements or
    their priorities differ. Otherwise, only the first one would ever be used:
    the second one raises a `ValueError`, when it is added or merged.
    """

    def _check_free(self, path, method, component, requirements, priority):
        group = self[path] if path in self else {}
        for route in group.get(method, ()):
            if (route.priority == priority
                    and route.requirements == requirements):
                raise ValueError(
                    f"{method} {path!r} already has {route.component!r}: "
                    f"{component!r} needs other requirements or another "
                    "priority.")

    def _check_mergeable(self, other: BaseRouter):
        for path, group in other.items():
            for method, routes in group.items():
                for route in routes:
                    self._check_free(path, method, *route)

    def add(self, path, namespace, component, name=None,
            requirements=None, priority=0):
        self._check_free(
            path, namespace, component, requirements or {}, priority)
        return super().add(
            path, namespace, component, name=name,
            requirements=requirements, priority=priority)

    def __or__(self, other):
        if isinstance(other, BaseRouter):
            self._check_mergeable(other)
        return super().__or__(other)

    def __ior__(self, other):
        if isinstance(other, BaseRouter):
            self._check_mergeable(other)
        return super().__ior__(other)

    def get(self, path: str, method: HTTPMethod, extra: dict | None = None):
        found = super().get(path, method, extra)
        if found is None and method == "HEAD":
            return super().get(path, "GET", extra)
        return found

    def register(
        self,
        path: str,
        methods: HTTPMethods = None,
        pipeline: Sequence[Wrapper] | None = None,
        name: str | None = None,
        requirements: dict | None = None,
        priority: int = 0,
    ):
        def routing(value: Any):
            for endpoint, verbs in get_endpoints(value, methods):
                if pipeline:
                    endpoint = chain_wrap(pipeline, endpoint)
                for verb in verbs:
                    self.add(
                        path,
                        verb,
                        endpoint,
                        name=name,
                        requirements=requirements,
                        priority=priority,
                    )
            return value

        return routing


@dataclass(kw_only=True, repr=False)
class RouteResolver(URIResolver):

    router: Router = field(default_factory=Router)

    def resolve(self, request):
        extra = request.get(Extra)
        extra['request'] = request

        route: MatchedRoute | None = self.router.get(
            request.path, request.method, extra=extra
        )
        if route is None:
            group = self.router.get_group(request.path)
            raise routing_error([group], request.method, extra)

        params = request.get(Params)
        params.update(route.params)
        request.route = route
        return route.component(request)

    def path_for(self, name: str, /, **namespace):
        return self.router.path_for(name, **namespace)

    def __or__(self, other: "RouteResolver") -> "RouteResolver":
        if not isinstance(other, RouteResolver):
            return NotImplemented
        return self.__class__(router=self.router | other.router)

    def __ior__(self, other: "RouteResolver") -> "RouteResolver":
        if not isinstance(other, RouteResolver):
            return NotImplemented
        # A new one: the current router may be shared.
        self.router = self.router | other.router
        return self

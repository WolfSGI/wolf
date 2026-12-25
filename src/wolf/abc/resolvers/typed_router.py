import typing as t
from collections import defaultdict
from wolf.pipeline import Wrapper, chain_wrap
from signature_registries import TypedValue
from .routing import Router, HTTPMethods, RouteGroup, get_endpoints


class TypedRouter(TypedValue[t.Any, Router], defaultdict):

    def __init__(self):
        defaultdict.__init__(self, Router)

    def add(
            self,
            root: t.Type[t.Any],
            path: str,
            method: str,
            factory: t.Callable,
            **kwargs
    ):
        return self[root].add(path, method, factory, **kwargs)

    def register(
        self,
        root: t.Type,
        path: str,
        methods: HTTPMethods | None = None,
        pipeline: t.Sequence[Wrapper] | None = None,
        **kwargs,
    ):
        def routing(value: t.Any):
            for endpoint, verbs in get_endpoints(value, methods):
                if pipeline:
                    endpoint = chain_wrap(pipeline, endpoint)
                for verb in verbs:
                    self.add(root, path, verb, endpoint, **kwargs)
            return value

        return routing

    def match(
            self,
            context: t.Any,
            path: str,
            method: str,
            extra: dict | None = None
    ):
        for router in self.lookup(context.__class__):
            matched = router.get(path, method, extra=extra)
            if matched is not None:
                return matched

    def get_groups(
            self, context: t.Any, path: str) -> t.Iterator[RouteGroup | None]:
        """What each router tried by `match` has for a path."""
        for router in self.lookup(context.__class__):
            yield router.get_group(path)

    def route_for(self, context: t.Any, name: str, /, **params):
        for router in self.lookup(context.__class__):
            path = router.path_for(name, **params)
            if path is not None:
                return path

    def __ior__(self, other: "TypedRouter"):
        for cls, router in other.items():
            # A missing router is created: `other` keeps its own.
            self[cls] |= router
        return self

    def __or__(self, other: "TypedRouter"):
        new = self.__class__()
        new |= self
        new |= other
        return new

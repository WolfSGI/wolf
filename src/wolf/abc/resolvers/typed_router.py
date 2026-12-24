import typing as t
from collections import defaultdict
from wolf.pipeline import chain_wrap
from signature_registries import TypedValue
from .routing import Router, HTTPMethods, Mismatch, get_endpoints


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
        pipeline=None,
        methods: HTTPMethods | None = None,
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

    def get_mismatches(
            self,
            context: t.Any,
            path: str,
            method: str,
            extra: dict | None = None
    ) -> t.Iterator[Mismatch]:
        """Why `match` returns None, for each router it tried."""
        for router in self.lookup(context.__class__):
            mismatch = router.get_mismatch(path, method, extra=extra)
            if mismatch is not None:
                yield mismatch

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

import inspect
from collections.abc import Callable, Iterator
from types import FunctionType
from typing import Sequence, Any, get_args
from autorouting import Router as BaseRouter, MatchedRoute
from kettu.types import HTTPMethod, HTTPMethods
from wolf.pipeline import Wrapper, chain_wrap
from . import APIView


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


class Router(BaseRouter):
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

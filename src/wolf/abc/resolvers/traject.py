import typing as t
from collections.abc import Mapping
from pathlib import PurePosixPath
from inspect import signature, _empty as empty, isclass
from wolf.abc.request import RequestProtocol
from signature_registries.typed import TypedSet
from . import Located
from .typed_router import TypedRouter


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
    pass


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
        if node1 == node2:
            return path_list[0]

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
        raise LookupError("No path found.")

    def __ior__(self, other: "ContextRegistry"):
        new: ContextRegistry = super().__ior__(other)
        new._reverse |= other._reverse
        return new


__all__ = [
    "ContextNotFound",
    "Factory",
    "ViewRegistry",
    "ContextRegistry",
]

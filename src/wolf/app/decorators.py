import wrapt
from collections.abc import Callable, Iterator
from inspect import Parameter, Signature
from types import NoneType
from typing import Any, NamedTuple, get_args
from wolf.app.request import Request


class Dependency(NamedTuple):
    name: str
    type_: Any
    default: Any = Parameter.empty


def find_service_type(annotation: Any) -> Any:
    """The service of 'User | None' is 'User': None is for the default."""
    types = get_args(annotation)
    if len(types) == 2 and NoneType in types:
        return types[types[0] is NoneType]
    return annotation


def find_dependencies(signature: Signature) -> Iterator[Dependency]:
    """The parameters that can be services: the ones with an annotation."""
    for name, parameter in signature.parameters.items():
        if parameter.kind is Parameter.POSITIONAL_ONLY:
            raise TypeError(f"Parameter {name!r} can't be given by name.")
        if parameter.kind in (Parameter.VAR_POSITIONAL, Parameter.VAR_KEYWORD):
            continue
        if parameter.annotation is not Parameter.empty:
            yield Dependency(
                name,
                find_service_type(parameter.annotation),
                parameter.default
            )


def ondemand(func: Callable) -> Callable:
    """Call a function with the services it asks for.

    A parameter is, in this order: the named argument that was given, such as
    a route variable; the service of its type; its default value. The
    positional arguments are ignored, but the request.
    """
    # The annotations are strings with `from __future__ import annotations`.
    signature = Signature.from_callable(func, eval_str=True)
    dependencies = tuple(find_dependencies(signature))
    parameters = frozenset(signature.parameters)
    takes_everything = any(
        parameter.kind is Parameter.VAR_KEYWORD
        for parameter in signature.parameters.values())

    @wrapt.decorator
    def dispatch(wrapped, instance, args, kwargs):
        request: Request = args[0]
        arguments = kwargs if takes_everything else {
            name: value for name, value in kwargs.items()
            if name in parameters
        }
        for name, type_, default in dependencies:
            if name in arguments:
                continue
            if default is Parameter.empty:
                arguments[name] = request.get(type_)
            else:
                arguments[name] = request.get(type_, default=default)
        return wrapped(**arguments)

    return dispatch(func)

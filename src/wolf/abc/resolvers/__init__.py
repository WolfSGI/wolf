from typing import Protocol, Any
from urllib.parse import quote
from wrapt import ObjectProxy
from wolf.abc.request import RequestProtocol
from wolf.abc.response import ResponseProtocol


class APIView:
    """Marker class that has methods named after HTTP METHODS.
    """
    pass


class Located(ObjectProxy):
    """An object, and where it was found.

    The object itself is left untouched: it may be shared, or persistent.
    """

    # wrapt only keeps on the proxy the attributes that its class has.
    # Without a value here, they would be set on the wrapped object.
    __parent__: Any = None
    __path__: str = ""
    __id__: str | None = None

    def __init__(self, wrapped, *,
                 parent: Any, path: str, id: str | None = None):
        super().__init__(wrapped)
        self.__parent__ = parent
        self.__id__ = id
        if type(parent) is Located:
            self.__path__ = parent.__path__ + path
        else:
            self.__path__ = path


def located_path(context: Any) -> str:
    """The path of a context, as it is written in a URL.

    What is not located is the root: its path is empty.
    """
    if type(context) is not Located:
        return ""
    # It was decoded, like the path of the request it comes from.
    return quote(context.__path__)


class Extra(dict):
    pass


class Params(dict):
    pass


class URIResolver(Protocol):

    def resolve(self, request: RequestProtocol) -> ResponseProtocol:
        raise NotImplementedError("this method needs to be overridden.")

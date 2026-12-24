from typing import Protocol, Any
from abc import abstractmethod
from wrapt import ObjectProxy
from wolf.abc.request import RequestProtocol
from wolf.abc.response import ResponseProtocol, FileResponseProtocol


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


class Extra(dict):
    pass


class Params(dict):
    pass


class URIResolver(Protocol):

    def resolve(
            self, request: RequestProtocol
    ) -> ResponseProtocol | FileResponseProtocol:
        raise NotImplementedError("this method needs to be overridden.")

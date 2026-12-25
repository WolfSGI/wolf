import typing as t
from wrapt import ObjectProxy
from collections import UserDict


class Contained(ObjectProxy):

    # wrapt only keeps on the proxy the attributes that its class has.
    # Without a value here, the name would be set on the wrapped object.
    __uri__: str = ""

    def __init__(self, wrapped: t.Any, name: str):
        super().__init__(wrapped)
        self.__uri__ = name


class Container(UserDict):

    def __setitem__(self, key, value):
        value = Contained(value, key)
        super().__setitem__(key, value)

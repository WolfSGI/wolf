from abc import ABC, abstractmethod
from collections.abc import Callable
from http import HTTPStatus
from typing import Any
from kettu.headers import Cookies
from kettu.response import ResponseHeaders


class ResponseProtocol(ABC):
    """What the middlewares and the reusable packages can rely on."""

    status: HTTPStatus
    headers: ResponseHeaders
    body: Any

    @property
    @abstractmethod
    def cookies(self) -> Cookies: ...

    @abstractmethod
    def add_finisher(
            self, task: Callable[["ResponseProtocol"], None]) -> None:
        """Something to call once the response was sent."""

    @classmethod
    @abstractmethod
    def json(cls, data: Any, *args, **kwargs) -> "ResponseProtocol": ...

    @classmethod
    @abstractmethod
    def html(cls, body: str | bytes, *args, **kwargs) -> "ResponseProtocol":
        ...

    @classmethod
    @abstractmethod
    def redirect(cls, location: str, *args, **kwargs) -> "ResponseProtocol":
        ...

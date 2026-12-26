from typing import Any
from kettu.request import RequestHeaders
from wolf.wsgi.types import WSGIEnviron


class Headers(RequestHeaders):
    """The headers of a WSGI request, each one parsed when it is first read."""

    __slots__ = ("environ",)

    def __init__(self, environ: WSGIEnviron):
        super().__init__()
        self.environ = environ

    def get_raw(self, name: str) -> str | None:
        key = name.upper().replace("-", "_")
        if key not in ("CONTENT_TYPE", "CONTENT_LENGTH"):
            key = f"HTTP_{key}"
        return self.environ.get(key)

    def get(self, name: str, default: Any = None) -> str | Any:
        """Any header, as it was received. An empty one is a missing one."""
        return self.get_raw(name) or default

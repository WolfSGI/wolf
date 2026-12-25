import re
import typing as t
from collections import deque
from wolf.abc.request import RequestProtocol
from .consumers import ConsumerRegistry, base_consumers
from .consumers import BaseConsumer


class PublicationRoot:
    pass


class Publisher:
    """A publisher using model and view lookup components.
    """
    def __init__(self, consumers: ConsumerRegistry = base_consumers):
        self.consumers = consumers

    def publish(
            self, request: RequestProtocol, obj: PublicationRoot
    ) -> tuple[t.Any, str]:
        # The server already decoded this path. Decoded twice, it could reach
        # an object that the middlewares did not see: '/%61dmin' is not under
        # '/admin' for them.
        stack = deque(re.split(r'/+', request.path.strip('/')))
        unconsumed = stack.copy()
        while unconsumed:
            for consumer in self.consumers.consumers_for(obj):
                any_consumed, obj, unconsumed = consumer(
                    request, obj, unconsumed)
                if any_consumed:
                    break
            else:
                # nothing could be consumed
                return obj, '/'.join(unconsumed)
        return obj, '/'.join(unconsumed)

    def __or__(self, other: "Publisher") -> "Publisher":
        if not isinstance(other, Publisher):
            return NotImplemented
        return self.__class__(self.consumers | other.consumers)

    def __ior__(self, other: "Publisher") -> "Publisher":
        if not isinstance(other, Publisher):
            return NotImplemented
        # A new one: the publishers share `base_consumers` by default.
        self.consumers = self.consumers | other.consumers
        return self


__all__ = [
    "PublicationRoot",
    "Publisher",
    "ConsumerRegistry",
    "BaseConsumer",
    "base_consumers",
]

from typing import Callable, Sequence
from functools import update_wrapper


Wrapper = Callable[[Callable], Callable]


def chain_wrap(chain: Sequence[Wrapper], endpoint: Callable) -> Callable:
    """Wrap an endpoint. The first middleware is called first.

    Each one takes the name and the documentation of what it wraps: they don't
    need `functools.wraps`.
    """
    wrapped = endpoint
    for middleware in reversed(chain):
        wrapping = middleware(wrapped)
        update_wrapper(wrapping, wrapped)
        wrapped = wrapping
    return wrapped

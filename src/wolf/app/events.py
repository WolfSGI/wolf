from typing import NamedTuple
from blinker import NamedSignal, Namespace


class Lifecycle(NamedTuple):
    """What an application announces. It is the sender of each signal.

    - `on_init`: before the first request. It is not sent by wolf, but by the
      code that starts the server: `on_init.send(application)`.
    - `on_request`: a request was created. It is not bound to the services
      yet: `request.get` can't be used.
    - `on_response`: the view and the middlewares gave a response. The
      services are still open: an error here prevents the SQL session from
      being committed, but the HTTP session is already saved.
    - `on_error`: an unexpected error became a 500, or a handler of `errors`
      failed. The services are closed. A `HTTPError` is an answer, it is not
      announced. Neither is an error that has a handler.

    To use the services before or after a view, write a middleware. It runs
    while they are open::

        def audit(handler):
            def audited(request, *args, **kwargs):
                sqlsession = request.get(Session)  # That of sqlmodel.
                sqlsession.add(Visit(path=request.path))
                return handler(request, *args, **kwargs)
            return audited

        Application(resolver=resolver, middlewares=(audit,))

    Listed after `HTTPSession`, it also has the HTTP session and the user.
    """
    on_init: NamedSignal
    on_request: NamedSignal
    on_response: NamedSignal
    on_error: NamedSignal

    @classmethod
    def from_namespace(cls, namespace: Namespace):
        return cls(
            on_init=namespace.signal('initialize'),
            on_request=namespace.signal('on_request'),
            on_response=namespace.signal('on_response'),
            on_error=namespace.signal('on_error')
        )


class Events(Namespace):
    lifecycle: Lifecycle

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.lifecycle = Lifecycle.from_namespace(self)

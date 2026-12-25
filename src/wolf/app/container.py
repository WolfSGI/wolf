"""The services of a request, and what happens when they are closed.

A service can be a context manager: what follows its `yield` is run once the
view has answered. That is where some of them do their actual work::

    @contextmanager
    def sqlsession(self):
        with Session(self.engine) as session:
            yield session     # The view works.
            session.commit()  # The services are being closed.

This happens before anything is sent to the client: there is still time to
answer with an error. But `svcs.Container` only logs what a service raises
while it is closed. For a service that merely releases a resource, that is
harmless. Here the commit failed, nothing was saved, and the client would
receive the "200 OK" of the view.

`RequestContainer` raises that error instead, and the application answers with
a 500, as it does for an error of the view.


Writing a service
-----------------

- Tell when it has to be closed, if it commits or if it can't be undone: see
  the phases below. It is then told when the request has failed.

- svcs hides the errors of the request from the other services by default. One
  that saves something in another phase needs `suppress_context_exit=False`
  when it is registered: it would otherwise believe that everything went well,
  and save the work of a request that failed.

- An error raised while closing means "the request failed". If it doesn't
  matter, such as a temporary file that is already gone, the service has to
  catch it.


What a failure is
-----------------

An error raised by the view, a `HTTPError` included. A response is an answer,
whatever its status::

    raise HTTPError(400)  # Nothing is committed nor sent.
    return Response(400)  # What the view did before is committed.

`HTTPSession` follows the same rule.


The closing phases
------------------

The services are closed phase by phase, whatever the order in which the view
requested them:

1. `Phase.DEFAULT`: those that declare nothing. What can fail is done here,
   while everything can still be cancelled: storing a file, writing a log
   with the SQL session...
2. `Phase.COMMIT`: once everything else has succeeded.
3. `Phase.AFTER_COMMIT`: what can't be undone, or only makes sense once the
   data is saved: sending a mail, queuing a job, clearing a cache...
4. `Phase.RELEASE`: what protects or serves the other phases. A lock released
   earlier would be free before the commit: another request could take it, and
   read what is about to change. Also a temporary folder holding the
   attachments of a mail, or a timer for the whole request.

The phase is declared on the function that makes the service::

    @closing(Phase.COMMIT)
    @contextmanager
    def sqlsession(self):
        ...

Within a phase, they are closed in the reverse order of their creation: a
service can use those it requested when it was created.

When a service fails, those that remain are told, as if the view had failed. A
commit that fails thus prevents the mails from being sent.

While it is closed, a service can only use those that are still open: the ones
of a later phase, and the ones of its own phase created before it. Nothing
checks it here. A mail service writing to the SQL session as it sends its
messages would use a session already closed: that of wolf_sql raises an error,
another one could lose what is written.


Streaming a response
--------------------

A stream is read once the services are closed: that is what allows a 500 if
the commit fails. It can't use those of the view, but it can have its own::

    def export(request):
        services = request.services.registry

        def rows():
            with request.bind(services):
                for hero in request.get(Session).exec(select(Hero)):
                    yield f"{hero.name}\\n".encode()

        return Response(200, rows())

They are closed at the end of the stream, even if the client leaves before.
But the client has already received the "200 OK": an error can only interrupt
the response. And what a middleware gave to the request, such as the HTTP
session, is not there: read it in the view.


What the phases can't do
------------------------

- Cancel a commit. If a mail can't be sent after it, the client receives a
  500 although the data is saved. The same goes for an error in `RELEASE`.
  When it matters, save the message with the data, and send it later from a
  queue.

- Cancel what the first phase did outside of the database. A file stored
  before a failing commit remains, unless its service removes it.

- Include the HTTP session: its middleware saves it before the services are
  closed. A flash message can remain there after a failing commit.
"""
import structlog
import svcs
from collections.abc import Callable
from enum import IntEnum
from traceback import format_exception


logger = structlog.get_logger("wolf.app.container")


class Phase(IntEnum):
    """When a service is closed. They are described above."""
    DEFAULT = 0
    COMMIT = 1
    AFTER_COMMIT = 2
    RELEASE = 3


# Their services save or send something: they always have to know that the
# request has failed, even if `suppress_context_exit` was forgotten.
TOLD = frozenset((Phase.COMMIT, Phase.AFTER_COMMIT))


def closing[F: Callable](phase: Phase) -> Callable[[F], F]:
    """Declare the phase in which the services of a factory are closed."""

    def declare(factory: F) -> F:
        factory.__closing_phase__ = phase
        return factory

    return declare


def phase_of(service: svcs.RegisteredService) -> Phase:
    return getattr(service.factory, "__closing_phase__", Phase.DEFAULT)


class RequestContainer(svcs.Container):
    """Close the services by phase, without hiding their errors."""

    # The one that created this container: see `Request.bind`.
    request = None

    def register_local_factory(self, svc_type, *args, **kwargs) -> None:
        """Replace a service, even if it was already given.

        Otherwise, a user who logs in would remain unknown until the end of
        the request. The previous service is still closed with the others.
        """
        super().register_local_factory(svc_type, *args, **kwargs)
        # Private, like `_on_close` below. See `test_svcs_internals`.
        self._instantiated.pop(svc_type, None)

    def _next_to_close(self) -> int:
        """The index of the last created service of the earliest phase."""
        def order(index: int):
            service, _ = self._on_close[index]
            return phase_of(service), -index

        return min(range(len(self._on_close)), key=order)

    def close(self, exc_type=None, exc_val=None, exc_tb=None) -> None:
        """Close all the services, then raise the first error, if any.

        Given an error, that of the view, the caller is already raising it.
        It explains the failure better than its consequences, and it can be an
        answer, such as a 404: the errors of the services are only logged.
        """
        failure = None

        # `_on_close` is private, but svcs has no public way to know that a
        # service failed. See `test_svcs_internals`.
        # The next one is chosen each time: closing a service can create
        # another one, which has to be closed too.
        while self._on_close:
            service, manager = self._on_close.pop(self._next_to_close())
            try:
                if phase_of(service) in TOLD:
                    manager.__exit__(exc_type, exc_val, exc_tb)
                else:
                    service.close(manager, exc_type, exc_val, exc_tb)
            except Exception as err:
                # Formatted here: the logger could show the local variables,
                # hence read objects whose service is closed.
                logger.critical(
                    "A service failed while closing.",
                    service=service.name,
                    exception="".join(format_exception(err)).rstrip())
                if exc_val is None:
                    # From now on, the request has failed.
                    failure = err
                    exc_type, exc_val, exc_tb = (
                        type(err), err, err.__traceback__)

        super().close()  # For the rest: nothing is left to fail.
        if failure is not None:
            raise failure

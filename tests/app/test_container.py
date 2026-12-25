import pytest
import svcs
from itertools import permutations
from threading import Lock
from contextlib import contextmanager
from unittest.mock import Mock
from structlog.testing import capture_logs
from webtest.app import TestRequest as EnvironBuilder
from kettu.exceptions import HTTPError
from wolf.app import Application
from wolf.app.container import Phase, RequestContainer, closing
from wolf.app.response import Response


class First:
    pass


class Second:
    pass


class Third:
    pass


@pytest.fixture
def closed():
    """What each service was told when it was closed, in order."""
    return []


@pytest.fixture
def registry():
    return svcs.Registry()


@pytest.fixture
def register(registry, closed):

    def register(service, *, fails_with=None, phase=None, **options):

        @contextmanager
        def factory():
            error = None
            try:
                yield service()
            except Exception as exc:
                error = exc
                raise
            finally:
                closed.append((service, error))
                if fails_with is not None:
                    raise fails_with

        if phase is not None:
            factory = closing(phase)(factory)
        options.setdefault("suppress_context_exit", False)
        registry.register_factory(service, factory, **options)

    return register


def names(logs):
    return [log["service"].rsplit(".", 1)[1] for log in logs
            if log["event"] == "A service failed while closing."]


def test_svcs_internals(registry, register):
    """`RequestContainer` relies on private attributes of svcs.

    If this fails after an update of svcs, `RequestContainer` has to be
    adapted: the errors could be hidden again, or the services not replaced.
    """
    register(First)
    container = svcs.Container(registry)
    container.get(First)
    (service, _), = container._instantiated.values()
    assert isinstance(service, First)
    assert list(container._instantiated) == [First]
    # A value can be given there, without its registration.
    container._instantiated[Second] = "given", None
    assert container.get(Second) == "given"
    (service, manager), = container._on_close
    assert service.name.endswith("First")
    assert hasattr(service, "factory")
    assert hasattr(manager, "__exit__")
    container.close()
    assert container._on_close == []


def test_replace_a_service(registry, register, closed):
    register(First)
    with RequestContainer(registry) as container:
        given = container.get(First)
        for value in ("replaced", None, "again"):
            container.register_local_value(First, value)
            assert container.get(First) == value
        assert given not in (None, "again")
    assert closed == [(First, None)]


def test_local_value(registry):
    with RequestContainer(registry) as container:
        container.register_local_value(First, "given")
        assert container.get(First) == "given"
        # svcs would create one, at each request.
        assert container._lazy_local_registry is None

        container.register_local_factory(First, lambda: "made")
        assert container.get(First) == "made"
        container.register_local_value(First, "given again")
        assert container.get(First) == "given again"

    # For this request only.
    assert First not in container
    with RequestContainer(registry) as other:
        with pytest.raises(svcs.exceptions.ServiceNotFoundError):
            other.get(First)


def test_local_value_with_options(registry):
    ping = Mock()
    value = Mock(__enter__=Mock(return_value="entered"), __exit__=Mock())
    with RequestContainer(registry) as container:
        container.register_local_value(First, value, enter=True, ping=ping)
        assert container.get(First) == "entered"
    value.__exit__.assert_called_once()


def test_no_error(registry, register, closed):
    register(First)
    register(Second)
    with RequestContainer(registry) as container:
        container.get(First, Second)
    assert closed == [(Second, None), (First, None)]
    assert First not in container


def test_unused_service(registry, register, closed):
    register(First, fails_with=ValueError("first"))
    with RequestContainer(registry):
        pass
    assert closed == []


def test_error_is_raised_and_the_others_are_closed(
        registry, register, closed):
    error = ValueError("second")
    register(First)
    register(Second, fails_with=error)
    register(Third)
    with capture_logs() as logs:
        with pytest.raises(ValueError) as raised:
            with RequestContainer(registry) as container:
                container.get(First, Second, Third)

    assert raised.value is error
    # The third was closed before the error.
    assert closed == [(Third, None), (Second, None), (First, error)]
    assert names(logs) == ["Second"]
    assert "ValueError: second" in logs[0]["exception"]
    assert First not in container


def test_first_of_several_errors_is_raised(registry, register, closed):
    first, third = ValueError("first"), ValueError("third")
    register(First, fails_with=first)
    register(Second)
    register(Third, fails_with=third)
    with capture_logs() as logs:
        with pytest.raises(ValueError) as raised:
            with RequestContainer(registry) as container:
                container.get(First, Second, Third)

    assert raised.value is third
    assert closed == [(Third, None), (Second, third), (First, third)]
    assert names(logs) == ["Third", "First"]


def test_error_of_the_view_is_kept(registry, register, closed):
    error = RuntimeError("view")
    register(First)
    register(Second, fails_with=ValueError("second"))
    with capture_logs() as logs:
        with pytest.raises(RuntimeError) as raised:
            with RequestContainer(registry) as container:
                container.get(First, Second)
                raise error

    assert raised.value is error
    assert closed == [(Second, error), (First, error)]
    assert names(logs) == ["Second"]


def test_suppress_context_exit(registry, register, closed):
    """The service is not told about the error, but its own is raised."""
    register(First, suppress_context_exit=True)
    register(Second, suppress_context_exit=True, fails_with=ValueError())
    with pytest.raises(ValueError):
        with RequestContainer(registry) as container:
            container.get(First, Second)
    assert closed == [(Second, None), (First, None)]


@pytest.mark.parametrize("phase, told", (
    (Phase.DEFAULT, False),
    (Phase.COMMIT, True),
    (Phase.AFTER_COMMIT, True),
    (Phase.RELEASE, False),
))
def test_phases_that_are_always_told(registry, register, closed, phase, told):
    """Without the flag of svcs, which is easily forgotten."""
    register(First, phase=phase, suppress_context_exit=True)
    error = HTTPError(400)
    with pytest.raises(HTTPError):
        with RequestContainer(registry) as container:
            container.get(First)
            raise error
    assert closed == [(First, error if told else None)]


@pytest.mark.parametrize("order", list(permutations((First, Second, Third))))
def test_no_phase(registry, register, closed, order):
    """Without a phase: the reverse order of the creation, as svcs does."""
    for service in order:
        register(service)
    for container_class in (svcs.Container, RequestContainer):
        closed.clear()
        with container_class(registry) as container:
            container.get(*order)
        assert closed == [(service, None) for service in reversed(order)]


@pytest.mark.parametrize("order", list(permutations(Phase)))
def test_phases(registry, closed, order):
    services = {phase: type(phase.name, (), {}) for phase in Phase}

    def factory_of(phase):
        @closing(phase)
        @contextmanager
        def factory():
            yield services[phase]()
            closed.append(phase)
        return factory

    for phase in Phase:
        registry.register_factory(services[phase], factory_of(phase))
    with RequestContainer(registry) as container:
        container.get(*(services[phase] for phase in order))
    assert closed == [
        Phase.DEFAULT, Phase.COMMIT, Phase.AFTER_COMMIT, Phase.RELEASE]


def test_reverse_order_within_a_phase(registry, register, closed):
    register(First, phase=Phase.COMMIT)
    register(Second)
    register(Third, phase=Phase.COMMIT)
    with RequestContainer(registry) as container:
        container.get(First, Second, Third)
    assert closed == [(Second, None), (Third, None), (First, None)]


@pytest.mark.parametrize("order", list(permutations((First, Second, Third))))
def test_later_phases_are_told_about_an_error(
        registry, register, closed, order):
    error = ValueError("commit")
    register(First)
    register(Second, phase=Phase.COMMIT, fails_with=error)
    register(Third, phase=Phase.AFTER_COMMIT)
    with pytest.raises(ValueError):
        with RequestContainer(registry) as container:
            container.get(*order)
    assert closed == [(First, None), (Second, None), (Third, error)]


@pytest.mark.parametrize("phase", Phase)
def test_service_created_while_closing(registry, register, closed, phase):
    """It is closed too, even if its phase is over."""
    @closing(Phase.COMMIT)
    def factory(svcs_container: svcs.Container):
        yield First()
        svcs_container.get(Second)

    registry.register_factory(First, factory)
    register(Second, phase=phase)
    with RequestContainer(registry) as container:
        container.get(First)
    assert closed == [(Second, None)]


@pytest.mark.parametrize("phase, protected", [
    (None, False),
    (Phase.RELEASE, True),
])
def test_release_a_lock(registry, phase, protected):
    """The lock has to be held until the commit is over."""
    lock = Lock()
    held = []

    @contextmanager
    def locked():
        with lock:
            yield First()

    @closing(Phase.COMMIT)
    @contextmanager
    def commit():
        yield Second()
        held.append(lock.locked())

    if phase is not None:
        locked = closing(phase)(locked)
    registry.register_factory(First, locked)
    registry.register_factory(Second, commit)
    with RequestContainer(registry) as container:
        container.get(First, Second)
    assert held == [protected]
    assert not lock.locked()


def call(registry, view):
    app = Application(resolver=Mock(resolve=view), services=registry)
    errors = []

    def on_error(sender, exc_info):
        errors.append(exc_info[1])

    app.events.lifecycle.on_error.connect(on_error)
    start_response = Mock()
    body = b"".join(app(EnvironBuilder.blank("/").environ, start_response))
    start_response.assert_called_once()
    return start_response.call_args.args[0], body, errors


def test_response(registry, register):
    error = ValueError("a secret")
    register(First, fails_with=error)

    def view(request):
        request.get(First)
        return Response(200, "Saved.")

    status, body, errors = call(registry, view)
    assert status == "500 Internal Server Error"
    assert b"Saved." not in body
    assert b"a secret" not in body
    assert errors == [error]


def test_streamed_response(registry, register, closed):
    """The services are closed before the first block is sent."""
    def blocks():
        assert closed
        yield b"Some "
        yield b"blocks."

    def view(request):
        request.get(First)
        return Response(200, blocks())

    register(First)
    assert call(registry, view) == ("200 OK", b"Some blocks.", [])


def test_streamed_response_error(registry, register):
    sent = []

    def blocks():
        sent.append(True)
        yield b"Some blocks."

    def view(request):
        request.get(First)
        return Response(200, blocks())

    register(First, fails_with=ValueError())
    status, body, errors = call(registry, view)
    assert status == "500 Internal Server Error"
    assert not sent


def test_http_error_is_still_the_answer(registry, register):
    def view(request):
        request.get(First)
        raise HTTPError(404, "Not here.")

    register(First, fails_with=ValueError())
    assert call(registry, view) == ("404 Not Found", b"Not here.", [])


@pytest.mark.parametrize("read", (1, 3))
def test_stream_with_its_own_services(registry, register, closed, read):
    """The first ones are closed before it starts, the others with it."""
    seen = []

    def view(request):
        services = request.services.registry
        seen.append(request.get(First))

        def blocks():
            assert len(closed) == 1
            with pytest.raises(RuntimeError):
                request.get(First)
            with request.bind(services):
                seen.append(request.get(First))
                yield b"Some "
                yield b"blocks."

        return Response(200, blocks())

    register(First)
    app = Application(resolver=Mock(resolve=view), services=registry)
    result = app(EnvironBuilder.blank("/").environ, Mock())
    received = [block for block, _ in zip(result, range(read))]
    # The server does it, even if the client left.
    result.close()

    assert received == [b"Some ", b"blocks."][:read]
    assert seen[0] is not seen[1]
    assert [service for service, _ in closed] == [First, First]

from unittest.mock import Mock
from webtest.app import TestRequest as EnvironBuilder
from wolf.app import Application
from wolf.app.response import Response
from wolf.app.events import Events, Lifecycle
from blinker import NamedSignal, Namespace


def test_events_lifecycle():
    events = Events()
    assert isinstance(events, Namespace)
    assert isinstance(events.lifecycle, Lifecycle)
    assert len(events.lifecycle) == 4

    assert events.signal('initialize') is events.lifecycle.on_init
    assert events.signal('on_request') is events.lifecycle.on_request
    assert events.signal('on_response') is events.lifecycle.on_response
    assert events.signal('on_error') is events.lifecycle.on_error


def test_events_casting():
    ns = Namespace()
    previous_on_init = ns.signal('initialize')

    events = Events(ns)
    assert events.signal('initialize') is previous_on_init
    assert events.lifecycle.on_init is previous_on_init

    new_on_request = ns.signal('on_request')
    assert events.lifecycle.on_request is not new_on_request


def test_events_mapping():
    some_signal = NamedSignal('a signal')
    events = Events({
        'on_error': some_signal
    })
    assert events.lifecycle.on_error is some_signal


def test_events_and_services():
    """What the documentation of `Lifecycle` tells about them."""
    class Database:
        pass

    seen = []

    def can_use_the_services(request):
        try:
            return isinstance(request.get(Database), Database)
        except RuntimeError:
            return False

    def middleware(handler):
        def wrapper(request):
            seen.append(("middleware", can_use_the_services(request)))
            requests.append(request)
            return handler(request)
        return wrapper

    requests = []
    views = {"/": lambda request: Response.html("")}
    app = Application(
        resolver=Mock(resolve=lambda request: views[request.path](request)),
        middlewares=(middleware,))
    app.services.register_factory(Database, Database)

    def on_request(sender, request):
        assert sender is app
        seen.append(("on_request", can_use_the_services(request)))

    def on_response(sender, response):
        assert sender is app
        seen.append(("on_response", can_use_the_services(requests[-1])))

    def on_error(sender, exc_info):
        assert sender is app
        seen.append(("on_error", can_use_the_services(requests[-1])))

    app.events.lifecycle.on_request.connect(on_request)
    app.events.lifecycle.on_response.connect(on_response)
    app.events.lifecycle.on_error.connect(on_error)

    b"".join(app(EnvironBuilder.blank("/").environ, Mock()))
    assert seen == [
        ("on_request", False), ("middleware", True), ("on_response", True)]

    seen.clear()
    b"".join(app(EnvironBuilder.blank("/missing").environ, Mock()))
    assert seen == [
        ("on_request", False), ("middleware", True), ("on_error", False)]

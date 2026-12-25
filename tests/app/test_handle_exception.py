import sys
import pytest
import structlog
from collections import UserDict
from contextlib import contextmanager
from http import HTTPStatus
from unittest.mock import Mock, patch
from structlog import DropEvent
from structlog.testing import capture_logs
from webtest.app import TestRequest as EnvironBuilder
from kettu.exceptions import HTTPError
from wolf.app import Application
from wolf.app.nodes import Mapping, Node


SECRET = "could not connect to postgres://admin:secret@db"


@pytest.fixture
def app():
    return Application(resolver=Mock(resolve=Mock(return_value=None)))


def call(app):
    """Give the status, the body and what was logged as critical."""
    start_response = Mock()
    environ = EnvironBuilder.blank("/").environ
    with capture_logs() as logs:
        body = b"".join(app(environ, start_response))
    return start_response.call_args.args[0], body, [
        log for log in logs if log["log_level"] == "critical"]


def fail(*args, **kwargs):
    raise RuntimeError(SECRET)


def test_handle_exception_message_is_not_sent(app):
    app.resolver.resolve = fail
    status, body, logs = call(app)
    assert status == "500 Internal Server Error"
    assert body == HTTPStatus.INTERNAL_SERVER_ERROR.description.encode()


def test_handle_exception_is_logged(app):
    app.resolver.resolve = fail
    status, body, logs = call(app)
    assert [str(log["event"]) for log in logs] == [SECRET, SECRET]
    assert [log["exc_info"] for log in logs] == [True, False]


def test_handle_exception_before_the_endpoint(app):
    app.events.lifecycle.on_request.connect(fail)
    status, body, (log,) = call(app)
    assert status == "500 Internal Server Error"
    assert SECRET.encode() not in body
    assert str(log["event"]) == SECRET


def test_handle_exception_reads_no_closed_service(app):
    """A traceback can show the local variables, hence read them.

    The objects of a database can't be read once it is closed.
    """
    class Folder(UserDict):
        closed = False

        def __len__(self):
            if self.closed:
                raise RuntimeError("The connection is closed.")
            return super().__len__()

    @contextmanager
    def open_folder():
        folder = Folder(name="value")
        yield folder
        folder.closed = True

    def view(request):
        folder = request.get(Folder)
        raise RuntimeError(f"{folder['name']} is wrong")

    def read_local_variables(logger, method, event):
        if event["exc_info"]:
            traceback = sys.exc_info()[2]
            while traceback is not None:
                for value in traceback.tb_frame.f_locals.values():
                    if isinstance(value, Folder):
                        read.append(len(value))
                traceback = traceback.tb_next
        raise DropEvent

    read = []
    app.services.register_factory(Folder, open_folder)
    app.resolver.resolve = view
    start_response = Mock()
    with patch("wolf.app.logger", structlog.wrap_logger(
            None, processors=[read_local_variables])):
        app(EnvironBuilder.blank("/").environ, start_response)
    assert start_response.call_args.args[0] == "500 Internal Server Error"
    assert read == [1]


def test_handle_exception_event(app):
    errors = []

    def on_error(sender, exc_info):
        errors.append((sender, str(exc_info[1])))

    app.events.lifecycle.on_error.connect(on_error)
    app.resolver.resolve = fail
    call(app)
    assert errors == [(app, SECRET)]


def test_handle_exception_ignores_http_errors(app):
    # They are meant for the client.
    app.resolver.resolve = Mock(side_effect=HTTPError(403, "Not yours."))
    assert call(app) == ("403 Forbidden", b"Not yours.", [])


class Failing(Node):
    def resolve(self, environ):
        fail()


class LettingThrough(Failing):
    def handle_exception(self, exc_info, environ):
        return None


def places(app, node):
    """Where a node can be: alone, in a mapping, or in an application."""
    app.sinks["/"] = node
    return node, Mapping({"/": node}), app


def test_handle_exception_of_a_node(app):
    for place in places(app, Failing()):
        status, body, (log,) = call(place)
        assert status == "500 Internal Server Error"
        assert body == HTTPStatus.INTERNAL_SERVER_ERROR.description.encode()
        assert str(log["event"]) == SECRET
        assert log["exc_info"][0] is RuntimeError


def test_handle_exception_let_through(app):
    for place in places(app, LettingThrough()):
        with pytest.raises(RuntimeError, match=SECRET):
            call(place)


def test_handle_exception_of_a_node_ignores_http_errors(app):
    # There is nothing in it.
    assert call(Mapping())[::2] == ("404 Not Found", [])

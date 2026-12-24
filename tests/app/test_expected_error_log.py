import pytest
from unittest.mock import Mock
from structlog.testing import capture_logs
from webtest.app import TestRequest as EnvironBuilder
from kettu.exceptions import HTTPError, ParsingException
from wolf.app import Application


def get_logs(error, path="/page"):
    app = Application(resolver=Mock(resolve=Mock(side_effect=error)))
    with capture_logs() as logs:
        app(EnvironBuilder.blank(path).environ, Mock())
    return logs


@pytest.mark.parametrize("error, event", (
    (HTTPError(404), "HTTPError(404)"),
    (HTTPError(403, "Not yours."), "HTTPError(403, 'Not yours.')"),
    (ParsingException("Malformed."), "ParsingException('Malformed.')"),
))
def test_expected_error_log(error, event):
    # On one line, without a traceback.
    assert get_logs(error) == [{
        "log_level": "debug",
        "event": event,
        "method": "GET",
        "path": "/page",
    }]


def test_unexpected_error_log():
    traced, summary = get_logs(RuntimeError("A mistake."))
    assert traced["log_level"] == summary["log_level"] == "critical"
    assert traced["exc_info"] is True

import pytest
from unittest.mock import Mock
from webtest.app import TestRequest as EnvironBuilder
from kettu.exceptions import ContentTooLarge
from wolf.app import Application
from wolf.app.response import Response


def call(handler, **headers):
    """Give the status, the body and the errors reported by the application."""
    app = Application(resolver=Mock(resolve=handler))
    errors = []

    def on_error(sender, exc_info):
        errors.append(exc_info[1])

    app.events.lifecycle.on_error.connect(on_error)
    environ = EnvironBuilder.blank('/?page=one').environ
    environ.update(headers)
    start_response = Mock()
    body = b''.join(app(environ, start_response))
    return start_response.call_args.args[0], body, errors


@pytest.mark.parametrize('name, value, attribute, message', [
    ('HTTP_ACCEPT', 'text/html;q=9', 'accept', None),
    ('HTTP_ACCEPT_LANGUAGE', 'fr;q=9', 'accept_language', None),
    ('HTTP_HOST', 'a b/c', 'host', b'Host: Host is malformed.'),
    ('HTTP_RANGE', 'bytes=5-1', 'range', b'Range: Range is malformed.'),
    ('HTTP_IF_MODIFIED_SINCE', 'yesterday', 'if_modified_since',
     b'If-Modified-Since: Date is malformed.'),
    ('CONTENT_TYPE', 'html', 'content_type', b'Content-Type: Content type is malformed.'),
])
def test_malformed_header(name, value, attribute, message):
    def handler(request):
        getattr(request.headers, attribute)

    status, body, errors = call(handler, **{name: value})
    assert status == '400 Bad Request'
    assert message is None or body == message
    assert not errors


def test_malformed_query_parameter():
    status, body, errors = call(lambda request: request.query.as_int('page'))
    assert status == '400 Bad Request'
    assert body == b"Query parameter 'page' is not an integer."
    assert not errors


def test_content_too_large():
    def handler(request):
        raise ContentTooLarge('Too many parts.')

    status, body, errors = call(handler)
    assert status.startswith('413 ')
    assert body == b'Too many parts.'
    assert not errors


def test_other_errors_are_not_client_errors():
    def handler(request):
        raise ValueError('An error of the developer.')

    status, body, errors = call(handler)
    assert status == '500 Internal Server Error'
    assert [str(error) for error in errors] == ['An error of the developer.']


def test_valid_request():
    status, body, errors = call(
        lambda request: Response(200, body=request.headers.accept.negotiate(
            ['application/json', 'text/html'])),
        HTTP_ACCEPT='text/html')
    assert (status, body, errors) == ('200 OK', b'text/html', [])

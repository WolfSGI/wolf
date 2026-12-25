import pytest
from unittest.mock import Mock
from webtest.app import TestRequest as EnvironBuilder
from kettu.exceptions import HTTPError
from wolf.resolvers.traversing import PublicationRoot
from wolf.app import Application
from wolf.resolvers.routing import RouteResolver
from wolf.resolvers.traject import TrajectResolver
from wolf.resolvers.traversing import TraversingResolver
from wolf.app.response import Response


class Accepts:
    """A requirement that knows what its refusal means."""
    error = HTTPError(406, "Only JSON.", {"Vary": "Accept"})

    def matches(self, request):
        return request.headers.accept.negotiate(["application/json"]) is not None


class Refuses:
    def matches(self, value):
        return False


def view(request, *, context=None):
    return Response(200)


def register(resolver, context, path, **options):
    """The views of a resolver depend on a context, but not its routes."""
    if isinstance(resolver, RouteResolver):
        return resolver.router.register(path, **options)(view)
    return resolver.views.register(context, path, **options)(view)


def call(resolver, method, path, accept="*/*"):
    app = Application(resolver=resolver)
    app.services.register_value(PublicationRoot, {})
    start_response = Mock()
    environ = EnvironBuilder.blank(
        path, method=method, headers={"Accept": accept}).environ
    body = b"".join(app(environ, start_response))
    status, headers = start_response.call_args.args
    return int(status[:3]), dict(headers), body


@pytest.fixture(params=(RouteResolver, TrajectResolver, TraversingResolver))
def resolver(request):
    return request.param()


def test_routing_error_unknown_path(resolver):
    register(resolver, object, "/page")
    assert call(resolver, "GET", "/page")[0] == 200
    status, headers, _ = call(resolver, "GET", "/unknown")
    assert status == 404
    assert "allow" not in headers


def test_routing_error_method(resolver):
    register(resolver, object, "/page", methods=["GET", "PUT"])
    status, headers, _ = call(resolver, "POST", "/page")
    assert (status, headers["allow"]) == (405, "GET, HEAD, PUT")


def test_routing_error_of_a_requirement(resolver):
    register(resolver, object, "/page", requirements={"request": Accepts()})
    assert call(resolver, "GET", "/page", "application/json")[0] == 200
    # The error is shared: it is the same the second time.
    for _ in range(2):
        status, headers, body = call(resolver, "GET", "/page", "text/html")
        assert (status, body) == (406, b"Only JSON.")
        assert headers["vary"] == "Accept"
    assert Accepts.error.__traceback__ is None


@pytest.mark.parametrize("requirements", (
    {"request": Refuses()},
    # Another type would not be enough.
    {"request": Accepts(), "other": Refuses()},
))
def test_routing_error_requirement_without_error(resolver, requirements):
    register(resolver, object, "/page", requirements=requirements)
    assert call(resolver, "GET", "/page", "text/html")[0] == 404


@pytest.mark.parametrize("cls", (TrajectResolver, TraversingResolver))
def test_routing_error_of_several_contexts(cls):
    class Root(dict):
        pass

    resolver = cls()
    register(resolver, dict, "/page", methods=["GET"])
    register(resolver, object, "/page", methods=["PUT"])
    groups = resolver.views.get_groups(Root(), "/page")
    assert [list(group) for group in groups] == [["GET"], ["PUT"]]
    if cls is TraversingResolver:
        # The views of the parent classes are allowed as well.
        status, headers, _ = call(resolver, "POST", "/page")
        assert (status, headers["allow"]) == (405, "GET, HEAD, PUT")

import pytest
from inspect import signature
from svcs import Registry
from svcs.exceptions import ServiceNotFoundError
from typing import Any
from webtest.app import TestRequest as EnvironBuilder
from wolf.abc.resolvers import APIView
from wolf.app.decorators import ondemand
from wolf.app.render import html
from wolf.app.request import Request
from wolf.rendering.ui import SubSlotRegistry


class User:
    id = "bob"


class Missing:
    """No service is registered for this one."""


@pytest.fixture
def request_():
    services = Registry()
    services.register_factory(User, User)
    request = Request(EnvironBuilder.blank("/").environ)
    with request.open(services):
        yield request


def test_ondemand_services(request_):
    @ondemand
    def view(user: User, request: Request):
        return user.id, request

    assert view(request_) == ("bob", request_)


def test_ondemand_missing_service(request_):
    @ondemand
    def view(missing: Missing):
        pass

    with pytest.raises(ServiceNotFoundError):
        view(request_)


def test_ondemand_default_value(request_):
    @ondemand
    def view(
            missing: Missing | None = None,
            user: User | None = None,
            page: int = 1
    ):
        return missing, user.id, page

    assert view(request_) == (None, "bob", 1)
    assert view(request_, page=2) == (None, "bob", 2)


def test_ondemand_optional_service_without_default(request_):
    @ondemand
    def view(user: User | None):
        return user.id

    @ondemand
    def failing_view(missing: Missing | None):
        pass

    assert view(request_) == "bob"
    # Without a default value, a service is required.
    with pytest.raises(ServiceNotFoundError):
        failing_view(request_)


def test_ondemand_annotations_as_strings(request_):
    @ondemand
    def view(user: "User", request: "Request"):
        return user.id

    assert view(request_) == "bob"


def test_ondemand_named_arguments(request_):
    @ondemand
    def view(user: User, uid):
        return user.id, uid

    assert view(request_, uid=1) == ("bob", 1)
    # What the function does not ask for is ignored.
    assert view(request_, uid=1, other=2) == ("bob", 1)
    # They take precedence over the services.
    other = User()
    other.id = "alice"
    assert view(request_, uid=1, user=other) == ("alice", 1)

    with pytest.raises(TypeError) as exc:
        view(request_)
    assert "'uid'" in str(exc.value)


def test_ondemand_any_named_argument(request_):
    @ondemand
    def view(user: User, **params):
        return user.id, params

    assert view(request_) == ("bob", {})
    assert view(request_, uid=1) == ("bob", {"uid": 1})


def test_ondemand_method(request_):
    class View(APIView):
        name = "view"

        @ondemand
        def GET(self, user: User):
            return self.name, user.id

    assert View().GET(request_) == ("view", "bob")


def test_ondemand_class(request_):
    @ondemand
    class View:
        def __init__(self, user: User):
            self.user = user

    assert View(request_).user.id == "bob"


def test_ondemand_with_html(request_):
    @html
    @ondemand
    def view(user: User):
        return user.id

    assert view(request_).body == "bob"


def test_ondemand_subslot(request_):
    subslots = SubSlotRegistry()

    @subslots.register(..., name="identity")
    @ondemand
    def identity(user: User):
        return user.id

    found = subslots.fetch(request_, object(), None, None, name="identity")
    # The other positional arguments are ignored.
    assert found(request_, object(), None, None) == "bob"


def test_ondemand_keeps_the_signature():
    def view(user: User, context: Any):
        """The documentation."""

    decorated = ondemand(view)
    assert signature(decorated) == signature(view)
    assert decorated.__name__ == "view"
    assert decorated.__doc__ == "The documentation."


def test_ondemand_positional_only_parameter():
    with pytest.raises(TypeError) as exc:
        @ondemand
        def view(user: User, /):
            pass
    assert str(exc.value) == "Parameter 'user' can't be given by name."

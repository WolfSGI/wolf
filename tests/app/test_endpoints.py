import pytest
import wrapt
from functools import partial
from wolf.abc.resolvers import APIView
from wolf.abc.resolvers.routing import Router, get_endpoints


def unnamed(func):
    def wrapper(*args):
        return func(*args)
    return wrapper


@wrapt.decorator
def decorated(wrapped, instance, args, kwargs):
    return wrapped(*args, **kwargs)


def view(request):
    return "function"


async def async_view(request):
    return "async"


class CallableView:
    def __call__(self, request):
        return "class"


class NotCallable:
    pass


class API(APIView):
    def GET(self, request):
        return "get"

    @decorated
    def POST(self, request):
        return "post"

    @unnamed
    def PUT(self, request):
        return "put"

    PATCH = PUT

    def helper(self):
        pass


@pytest.mark.parametrize("function", (view, async_view, decorated(view)))
def test_endpoints_of_function(function):
    assert list(get_endpoints(function)) == [(function, ["GET"])]
    assert list(get_endpoints(function, ["POST", "PUT"])) == [
        (function, ["POST", "PUT"])]


def test_endpoints_of_callable_class():
    (endpoint, methods), = get_endpoints(CallableView, ["POST"])
    assert isinstance(endpoint, CallableView)
    assert methods == ["POST"]


def test_endpoints_of_api_view():
    endpoints = {
        method: endpoint(None)
        for endpoint, methods in get_endpoints(API) for method in methods}
    assert endpoints == {
        "GET": "get", "POST": "post", "PUT": "put", "PATCH": "put"}


@pytest.mark.parametrize("value, methods, error", (
    (view, ["GET", "NOPE"], ValueError),
    (view, "GET", ValueError),
    (CallableView, ["NOPE"], ValueError),
    (NotCallable, None, AttributeError),
    (API, ["GET"], AttributeError),
    (partial(view), None, TypeError),
    (CallableView(), None, TypeError),
    ("view", None, TypeError),
))
def test_endpoints_refused(value, methods, error):
    router = Router()
    with pytest.raises(error):
        router.register("/", methods=methods)(value)
    assert not router


def test_endpoints_registered():
    router = Router()
    assert router.register("/api")(API) is API
    assert router.get("/api", "POST").component(None) == "post"
    assert router.get("/api", "DELETE") is None

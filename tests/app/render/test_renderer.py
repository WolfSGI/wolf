import pytest
from io import BytesIO
from svcs import Registry
from wolf.app.render import html, json, renderer
from wolf.app.request import Request
from wolf.app.response import FileWrapperResponse, Response
from wolf.rendering.ui import UI, query_slot


@pytest.fixture
def ui():
    return UI()


@pytest.fixture
def request_(ui):
    services = Registry()
    services.register_value(UI, ui)
    request = Request({})
    with request.open(services):
        yield request


@pytest.mark.parametrize("decorator", (html, json, renderer))
@pytest.mark.parametrize("response", (
    Response(200), FileWrapperResponse(BytesIO(b""))))
def test_responses_are_left_untouched(request_, decorator, response):
    assert decorator(lambda request: response)(request_) is response


def test_view_given_to_the_layout(ui, request_):
    views = []

    @ui.layouts.register(...)
    def layout(request, view, context, name, content):
        views.append(view)
        return content

    class View(dict):
        """An empty one is false."""

        @renderer
        def GET(self, request):
            return "content"

    empty, full = View(), View(a=1)
    assert empty.GET(request_) == full.GET(request_) == "content"
    assert views[0] is empty
    assert views[1] is full

    @renderer
    def function(request):
        return "content"

    function(request_)
    assert views[2] is function.__wrapped__


def test_slot_with_a_given_ui():
    """The service is not needed."""
    ui = UI()
    ui.slots.register(..., name="menu")(lambda request, **kwargs: "menu")
    request = Request({})
    with request.open(Registry()):
        assert query_slot({"request": request, "ui": ui}, "menu") == "menu"


def test_slot_with_the_registered_ui(ui, request_):
    ui.slots.register(..., name="menu")(lambda request, **kwargs: "menu")
    assert query_slot({"request": request_}, "menu") == "menu"

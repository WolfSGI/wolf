import re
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


def test_view_and_context_in_the_templates(ui, request_, tmp_path):
    """They are those of the page, in its layout and its slots too."""
    names = "${view.name} ${context}"
    (tmp_path / "page.pt").write_text(f"<p>page {names}</p>")
    (tmp_path / "layout.pt").write_text(
        f"<div>layout {names}"
        '<i tal:replace="structure slot:menu" />'
        '<i tal:replace="structure content" /></div>')
    (tmp_path / "menu.pt").write_text(
        f"<p>menu {names}</p>"
        '<i tal:repeat="item items" tal:replace="structure item" />')
    (tmp_path / "item.pt").write_text(f"<p>item {names}</p>")
    ui.templates.register(tmp_path)

    class Page:
        name = "Page"

        @renderer(template="page")
        def GET(self, request, *, context):
            return {}

    @ui.layouts.register(...)
    @renderer(template="layout", layout_name=None)
    def layout(request, view, context, name, content):
        return {"content": content}

    # For this view only: it has to be known in the layout.
    @ui.slots.register({"view": Page}, name="menu")
    @renderer(template="menu", layout_name=None)
    def menu(request, *, view, context, items):
        return {"items": [
            item(request, manager=menu, view=view, context=context)
            for item in items]}

    @ui.subslots.register(..., name="item")
    @renderer(template="item", layout_name=None)
    def item(request, manager, view, context):
        return {}

    rendered = Page().GET(request_, context="folder")
    assert re.findall("(\\w+) Page folder", rendered) == [
        "layout", "menu", "item", "page"]


def test_names_given_by_the_view(ui, request_, tmp_path):
    (tmp_path / "page.pt").write_text("<p>${view} ${context}</p>")
    ui.templates.register(tmp_path)

    @renderer(template="page", layout_name=None)
    def page(request, *, context):
        return {"view": "mine", "context": "too"}

    assert page(request_, context="folder") == "<p>mine too</p>"

import pytest
from prejudice.errors import ConstraintError
from svcs import Registry
from webtest.app import TestRequest as EnvironBuilder
from wolf.app import Application
from wolf.app.request import Request
from wolf.rendering.templates import Templates
from wolf.rendering.ui import UI, query_slot
from wolf.resolvers.routing import RouteResolver


class View:
    pass


class OtherView:
    pass


@pytest.fixture
def ui():
    return UI()


@pytest.fixture
def render(ui):
    """Renders a slot, as the `slot:` expression of a template does."""
    services = Registry()
    services.register_value(UI, ui)
    request = Request(EnvironBuilder.blank("/").environ)

    def render_slot(name, view=View(), context=None):
        return query_slot({
            "request": request, "view": view, "context": context, "ui": ui
        }, name)

    with request.open(services):
        yield render_slot


def refuse(*args, **kwargs):
    raise ConstraintError("No.")


def test_slot_rendering(ui, render):
    @ui.slots.register(..., name="menu")
    class Menu:
        def __call__(self, request, *, view, context, items):
            return [item(request, self, view, context) for item in items]

    @ui.subslots.register({"manager": Menu}, name="first")
    def first(request, manager, view, context):
        return "first"

    @ui.subslots.register(
        {"manager": Menu}, name="refused", conditions=(refuse,))
    def refused(request, manager, view, context):
        return "refused"

    assert render("menu") == ["first"]


def test_slot_unknown(ui, render):
    @ui.slots.register({"view": OtherView}, name="menu")
    def menu(request, *, view, context, items):
        return "menu"

    assert render("unknown") is None
    assert render("menu", view=View()) is None
    assert render("menu", view=OtherView()) == "menu"


def test_slot_refused_by_a_condition(ui, render):
    @ui.slots.register(..., name="menu", conditions=(refuse,))
    def menu(request, *, view, context, items):
        return "menu"

    assert render("menu") is None


@pytest.mark.parametrize("error", (KeyError, IndexError, LookupError))
def test_slot_error_while_rendering(ui, render, error):
    @ui.slots.register(..., name="menu")
    def menu(request, *, view, context, items):
        raise error("A mistake.")

    with pytest.raises(error, match="A mistake."):
        render("menu")


def test_slot_error_in_a_subslot(ui, render):
    @ui.slots.register(..., name="menu")
    def menu(request, *, view, context, items):
        return [item(request, menu, view, context) for item in items]

    @ui.subslots.register(..., name="first")
    def first(request, manager, view, context):
        return {}["missing"]

    with pytest.raises(KeyError, match="missing"):
        render("menu")


def test_slot_view_before_context(ui, render):
    class Folder:
        pass

    ui.slots.register({"context": Folder}, name="menu")(
        lambda request, **kwargs: "folder")
    assert render("menu", OtherView(), Folder()) == "folder"

    ui.slots.register({"view": View}, name="menu")(
        lambda request, **kwargs: "view")
    assert render("menu", OtherView(), Folder()) == "folder"
    assert render("menu", View(), Folder()) == "view"

    ui.slots.register({"view": View, "context": Folder}, name="menu")(
        lambda request, **kwargs: "view of a folder")
    assert render("menu", View(), Folder()) == "view of a folder"
    assert render("menu", View()) == "view"


def test_slot_ambiguous(ui, render):
    class Both(View, OtherView):
        pass

    for cls in (View, OtherView):
        ui.slots.register({"view": cls}, name="menu")(
            lambda request, **kwargs: "menu")

    assert render("menu") == "menu"
    with pytest.raises(LookupError):
        render("menu", view=Both())


def test_slot_in_a_template_loaded_before_the_ui(tmp_path):
    (tmp_path / "page.pt").write_text(
        '<p tal:content="structure slot:menu" />')
    template = Templates(tmp_path)["page"]
    ui = UI()
    ui.slots.register(..., name="menu")(lambda request, **kwargs: "menu")
    application = Application(resolver=RouteResolver())
    application.use(ui)
    request = Request(EnvironBuilder.blank("/").environ)
    with request.open(application.services):
        assert template.render(request=request) == "<p>menu</p>"

import pytest
import re
from html_resources.resources import CSSResource
from svcs import Registry
from webtest.app import TestRequest as EnvironBuilder
from wolf.app.render.html import BoundResources, html
from wolf.app.request import Request
from wolf.rendering.ui import UI


# Enough of them, so that a set can't be in the right order by chance.
SITE = [CSSResource(f"site{i}.css") for i in range(10)]
THEME = [CSSResource(f"theme{i}.css") for i in range(10)]
VIEW = [CSSResource(f"view{i}.css") for i in range(10)]


def paths(resources):
    return [resource.path for resource in resources]


@pytest.mark.parametrize("container", (list, tuple, iter, dict.fromkeys))
def test_ui_resources_order(container):
    ui = UI(resources=container(SITE))
    assert list(ui.resources) == SITE


@pytest.mark.parametrize("container", (set, frozenset))
def test_ui_resources_without_order(container):
    with pytest.raises(TypeError) as exc:
        UI(resources=container(SITE))
    assert "must be given as a list" in str(exc.value)


def test_ui_resources_are_not_shared():
    ui = UI()
    ui.resources.add(SITE[0])
    assert list(ui.resources) == [SITE[0]]
    assert list(UI().resources) == []


def test_ui_resources_merging_order():
    # What comes from the theme overrides the site.
    site, theme = UI(resources=SITE), UI(resources=[SITE[3], *THEME])
    assert list((site | theme).resources) == SITE + THEME
    assert list(site.resources) == SITE

    site |= theme
    assert list(site.resources) == SITE + THEME
    assert list(theme.resources) == [SITE[3], *THEME]


def test_ui_resources_order_in_the_page():
    services = Registry()
    services.register_value(UI, UI(resources=SITE) | UI(resources=THEME))
    services.register_factory(
        BoundResources, lambda: BoundResources("/static"))

    @html(resources=VIEW)
    def view(request):
        return "<html><head></head></html>"

    for _ in range(2):
        # The resources of the interface are not altered by a request.
        request = Request(EnvironBuilder.blank("/").environ)
        with request.open(services):
            body = view(request).body
        found = re.findall(r"/static/(\w+\.css)", body.decode())
        assert found == paths(SITE + THEME + VIEW)

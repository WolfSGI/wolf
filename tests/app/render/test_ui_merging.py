import operator
import pytest
from dataclasses import fields
from html_resources.resources import CSSResource
from wolf.rendering.templates import Templates
from wolf.rendering.ui import UI, SlotRegistry


REGISTRIES = ("slots", "subslots", "layouts")


def create_ui(tmp_path, name, shared):
    """An UI with something of its own, and something they all have."""
    folder = tmp_path / name
    folder.mkdir()
    for filename in (f"{name}.pt", "shared.pt"):
        (folder / filename).write_text(name)

    ui = UI(
        templates=Templates(folder),
        macros=Templates(folder),
        resources={CSSResource(f"/{name}.css"), CSSResource("/shared.css")}
    )
    for registry in REGISTRIES:
        for key in (name, "shared"):
            getattr(ui, registry).register(..., name=key)(shared)
    return ui


def content(ui):
    """The names found in each field, and what is behind the shared one."""
    found = {}
    for field in fields(ui):
        value = getattr(ui, field.name)
        if field.name in REGISTRIES:
            components = {
                proxy.__metadata__.name: proxy() for proxy in value.values()}
            found[field.name] = set(components), components["shared"]
        elif field.name == "resources":
            found[field.name] = {
                resource.path[1:-4] for resource in value}, None
        else:
            found[field.name] = (
                set(value), value.registry["shared"].read_text())
    return found


@pytest.fixture
def site(tmp_path):
    return create_ui(tmp_path, "site", lambda: "site")


@pytest.fixture
def theme(tmp_path):
    return create_ui(tmp_path, "theme", lambda: "theme")


@pytest.mark.parametrize("merge", (operator.or_, operator.ior))
def test_ui_merging(site, theme, merge):
    before = content(theme)
    merged = merge(site, theme)

    # Every field is merged, and the right one wins.
    for name, (names, shared) in content(merged).items():
        assert names == {"site", "theme", "shared"}, name
        assert shared in ("theme", None), name
    assert content(theme) == before


def test_ui_or_creates_another(site, theme):
    before = content(site)
    merged = site | theme
    assert merged is not site
    assert content(site) == before


def test_ui_ior_updates_the_left_one(site, theme):
    same = site
    site |= theme
    assert site is same


def test_ui_ior_does_not_alter_shared_registries(site, theme):
    # Such as those of a module, given to several interfaces.
    fields_of_site = {
        field.name: getattr(site, field.name) for field in fields(site)}
    other = UI(**fields_of_site)
    before = content(other)
    site |= theme
    assert content(site) != before
    assert content(other) == before


def test_ui_sees_what_is_registered_later():
    # The registries are not copied when the interface is created.
    slots = SlotRegistry()
    ui = UI(slots=slots)
    slots.register(..., name="late")(lambda: "late")
    assert [slot() for slot in ui.slots.values()] == ["late"]


@pytest.mark.parametrize("merge", (operator.or_, operator.ior))
def test_ui_merging_something_else(site, merge):
    with pytest.raises(TypeError):
        merge(site, {})

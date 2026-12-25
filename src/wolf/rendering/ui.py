import ast
from dataclasses import dataclass, field
from typing import Any, NamedTuple
from beartype import beartype
from chameleon_rs.codegen import template
from chameleon_rs.astutil import Symbol
from signature_registries import TypedRegistry, Registry
from html_resources.needed import NeededResources
from wolf.abc.request import RequestProtocol
from wolf.app.pluggability import Installable
from wolf.rendering.templates import Templates, EXPRESSION_TYPES


class SlotRegistry(TypedRegistry):
    @beartype
    class Types(NamedTuple):
        request: type[RequestProtocol] = RequestProtocol
        view: type = Any
        context: type = Any


class SubSlotRegistry(TypedRegistry):
    @beartype
    class Types(NamedTuple):
        request: type[RequestProtocol] = RequestProtocol
        manager: type = Any
        view: type = Any
        context: type = Any


class LayoutRegistry(TypedRegistry):
    @beartype
    class Types(NamedTuple):
        request: type[RequestProtocol] = RequestProtocol
        view: type = Any
        context: type = Any


def query_slot(econtext, name):
    """Compute the result of a slot expression.

    Nothing is rendered if there is no such slot for this view and context.
    Any error that happens beyond that is raised.
    """
    request = econtext.get("request")  # mandatory.
    context = econtext.get("context", object())
    view = econtext.get("view", object())
    ui = econtext.get("ui")
    if ui is None:
        ui = request.get(UI)

    found = ui.slots.lookup(request, view, context, name=name)
    if next(found, None) is None:
        return None

    # Still a LookupError if several slots are as specific as each other.
    manager = ui.slots.fetch(request, view, context, name=name)
    if manager.__evaluate__(request, view=view, context=context):
        return None

    if manager.__metadata__.isclass:
        manager = manager()

    subslots = [
        subslot
        for subslot in ui.subslots.match_grouped(
            request, manager, view, context
        ).values()
        if not subslot.__evaluate__(
            request, manager=manager, view=view, context=context)
    ]
    return manager(request, view=view, context=context, items=subslots)


class SlotExpr:
    """
    This is the interpreter of a slot: expression
    """

    def __init__(self, expression):
        self.expression = expression

    def __call__(self, target, engine):
        slot_name = self.expression.strip()
        value = template(
            "query_slot(econtext, name)",
            query_slot=Symbol(query_slot),  # ast of query_slot
            name=ast.Constant(slot_name),  # our name parameter to query_slot
            mode="eval",
        )
        return [ast.Assign(targets=[target], value=value)]


# Not when an UI is installed: a template can be loaded before.
EXPRESSION_TYPES["slot"] = SlotExpr


@dataclass(kw_only=True, slots=True, repr=False)
class UI(Installable):
    __provides__ = ["UI"]

    slots: Registry = field(default_factory=SlotRegistry)
    subslots: Registry = field(default_factory=SubSlotRegistry)
    layouts: Registry = field(default_factory=LayoutRegistry)
    templates: Templates = field(default_factory=Templates)
    macros: Templates = field(default_factory=Templates)
    # In the order of the page: a style can override the previous ones.
    resources: NeededResources = field(default_factory=NeededResources)

    def __post_init__(self):
        if isinstance(self.resources, (set, frozenset)):
            raise TypeError(
                "The order of a set changes at each start: "
                "the resources must be given as a list.")
        if not isinstance(self.resources, NeededResources):
            self.resources = NeededResources(self.resources)

    def install(self, application):
        application.services.register_value(UI, self)

    def __or__(self, other: "UI"):
        if not isinstance(other, UI):
            return NotImplemented
        return self.__class__(
            slots=self.slots | other.slots,
            subslots=self.subslots | other.subslots,
            layouts=self.layouts | other.layouts,
            templates=self.templates | other.templates,
            macros=self.macros | other.macros,
            resources=self.resources | other.resources,
        )

    def __ior__(self, other: "UI"):
        if not isinstance(other, UI):
            return NotImplemented
        # New ones: the current ones may be shared with other interfaces.
        self.slots = self.slots | other.slots
        self.subslots = self.subslots | other.subslots
        self.layouts = self.layouts | other.layouts
        self.templates = self.templates | other.templates
        self.macros = self.macros | other.macros
        self.resources = self.resources | other.resources
        return self

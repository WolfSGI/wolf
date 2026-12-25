import inspect
import typing as t
from pathlib import Path
from types import MappingProxyType
from collections.abc import Mapping, MutableMapping
from chameleon_rs.zpt import template


def scan_templates(path: Path, allowed_suffixes=(".pt", ".cpt")):
    for child in path.iterdir():
        if child.is_dir():
            yield from scan_templates(child, allowed_suffixes)
        elif child.is_file() and child.suffix in allowed_suffixes:
            yield child


EXPRESSION_TYPES = {}


class Templates(Mapping[str, template.PageTemplate]):
    """Template registry as a mapping.
    """

    registry: MutableMapping[str, Path]
    cache: MutableMapping[str, template.PageTemplate]
    extensions = {
        ".pt": template.PageTemplateFile,
        ".cpt": template.PageTemplateFile,
        ".txt": template.PageTextTemplateFile,
    }
    expression_types = MappingProxyType(EXPRESSION_TYPES)

    def __init__(self, path: t.Optional[Path | str] = None):
        self.registry = {}
        self.cache = {}

        if path:
            path = Path(path)
            if not path.is_absolute():
                # Relative to the module that creates the templates.
                caller = inspect.currentframe().f_back
                path = Path(caller.f_code.co_filename).parent / path

            self.register(path)

    def register(self, path: Path | str):
        path = Path(path)
        for tpl in scan_templates(path, set(self.extensions.keys())):
            name = tpl.relative_to(path).with_suffix("").as_posix()
            if conflict := self.registry.get(name):
                raise KeyError(
                    f"{name!r} exists: {tpl!r} overrides {conflict!r}."
                )
            self.registry[name] = tpl

    def __iter__(self):
        return iter(self.registry)

    def __len__(self):
        return len(self.registry)

    def __contains__(self, name) -> bool:
        # Without loading the template.
        return name in self.registry

    def macro(self, name: str, macroname: str):
        return self[name].macros[macroname]

    def __getitem__(self, name):
        if tpl := self.cache.get(name):
            return tpl

        if path := self.registry.get(name):
            factory = self.extensions[path.suffix]
            tpl = self.cache[name] = factory(path)
            tpl.expression_types |= self.expression_types
            return tpl

        raise KeyError(f"Template not found: {name}.")

    def __or__(self, reg: "Templates"):
        if not isinstance(reg, Templates):
            raise TypeError(
                f"Cannot merge {self.__class__!r} with {reg.__class__!r}."
            )
        templates = self.__class__()
        templates.registry = self.registry | reg.registry

        # ensure cache consistency.
        # Merged cache should have precedence on merged overriding templates
        templates.cache = {
            p: t for p, t in self.cache.items() if p not in reg.registry
        } | reg.cache
        return templates

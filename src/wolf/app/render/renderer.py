import wrapt
import functools
from wolf.rendering.ui import UI
from wolf.app.request import Request
from wolf.app.response import Response
from wolf.app.services.translation import Locale, Translator
from chameleon_rs.zpt.template import PageTemplate


def renderer(
    func=None,
    *,
    template: PageTemplate | str | None = None,
    layout_name: str | None = "",
):
    """Render what a view, a layout or a slot returns.

    With a template, this is a dict: the names of the template. Without one,
    this is the content itself. It is put in a layout, unless `layout_name` is
    None.

    A template also has `request`, `ui`, `macros`, `view` and `context`. These
    last two are those of the page, in a layout or a slot too, as long as they
    receive them by these names::

        @layouts.register(..., name="")
        @renderer(template="layout", layout_name=None)
        def layout(request, view, context, name, content):
            return {"content": content}

    A slot gives them to its items by name too::

        item(request, manager=self, view=view, context=context)
    """
    @wrapt.decorator
    def rendering_wrapper(
            wrapped, instance, args, kwargs
    ) -> str | Response:
        content = wrapped(*args, **kwargs)

        if isinstance(content, Response):
            return content

        request: Request = args[0]
        ui = request.get(UI, default=None)
        namespace = {
            "request": request,
            "ui": ui,
            "macros": ui.macros if ui is not None else None,
            "view": kwargs.get(
                "view", wrapped if instance is None else instance),
            "context": kwargs.get("context", object()),
        }

        if template is not None:
            if not isinstance(content, dict):
                raise TypeError("Template defined but no namespace returned.")
            if isinstance(template, str):
                if ui is None:
                    raise ValueError(
                        'Template URI can only be used if you have a UI.')
                tpl = ui.templates[template]
            else:
                tpl = template

            namespace |= content

            translator: Translator | None = request.get(
                Translator, default=None
            )
            locale: str | None = request.get(Locale, default=None)
            rendered = tpl.render(
                **namespace,
                translate=translator and translator.translate or None,
                target_language=locale,
            )

        elif isinstance(content, str):
            rendered = content
        else:
            raise TypeError(f"Unable to render type: {type(content)}.")

        if layout_name is not None:
            if ui is None:
                raise ValueError(
                    'Layout can only be used if you have a UI.')
            view = namespace["view"]
            context = namespace["context"]
            layout = ui.layouts.fetch(
                request, view, context, name=layout_name)
            return layout(
                request, view=view, context=context,
                name=layout_name, content=rendered)

        return rendered

    if func is None:
        return functools.partial(
            renderer, template=template, layout_name=layout_name)
    return rendering_wrapper(func)

import wrapt
import structlog
from pathlib import PurePosixPath
from typing import Sequence
from functools import partial
from wolf.rendering.ui import UI
from wolf.app.response import Response
from html_resources.resources import Resource
from html_resources.needed import NeededResources


logger = structlog.get_logger("wolf.app.render")


class BoundResources(NeededResources):

    def __init__(self, path: str | PurePosixPath, *args, **kwargs):
        self.path = PurePosixPath(path)
        super().__init__(*args, **kwargs)

    def apply(self, body: str | bytes, base_uri: str = "") -> bytes:
        if isinstance(body, str):
            body = body.encode()

        if len(self.data) == 0:
            return body

        # This is not a filesystem path: joined as such, an absolute path would
        # drop the base URI, and "http://" would lose a slash.
        uri = f"{base_uri.rstrip('/')}/{str(self.path).lstrip('/')}"

        top = b""
        bottom = b""
        for resource in self.unfold():
            if resource.bottom:
                bottom += resource.render(uri)
            else:
                top += resource.render(uri)

        if top:
            body = body.replace(b"</head>", top + b"</head>", 1)
        if bottom:
            # The last one: a script of the page can contain "</body>".
            before, closing, after = body.rpartition(b"</body>")
            if closing:
                body = before + bottom + closing + after
        return body


def html(func=None, *, resources: Sequence[Resource] | None = None):
    @wrapt.decorator
    def html_wrapper(
            wrapped, instance, args, kwargs
    ) -> Response:
        content = wrapped(*args, **kwargs)

        if isinstance(content, Response):
            return content

        if not isinstance(content, str):
            raise TypeError(f"Unable to render type: {type(content)}.")

        request = args[0]
        needed_resources = request.get(BoundResources, default=None)
        ui = request.get(UI, default=None)
        if needed_resources is None:
            if resources or (ui is not None and ui.resources):
                logger.warning(
                    "The resources are not added to the page: "
                    "no ResourceManager is installed.")
        else:
            if ui is not None and ui.resources:
                needed_resources.precede(ui.resources)
            if resources:
                needed_resources.update(resources)
            if needed_resources:
                # The URI is computed: only if there is something to add.
                content = needed_resources.apply(
                    content,
                    request.application_uri
                )

        return request.response_cls.html(content)

    if func is None:
        return partial(html, resources=resources)

    return html_wrapper(func)

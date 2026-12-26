from datetime import datetime, timezone
from http import HTTPStatus
from pathlib import PurePosixPath
from html_resources.store import Repository
from kettu.conditions import evaluate_conditions
from kettu.exceptions import HTTPError
from kettu.headers import ETag, parse_wsgi_path
from wolf.app.nodes import Node
from wolf.rendering.html import BoundResources
from wolf.app.request import Headers
from wolf.app.response import FileWrapperResponse, Response
from wolf.app.pluggability import Installable


class ResourceManager(Installable, Node):
    """Serve the files of a repository, under a path.

    By default, a browser keeps the files but asks each time if they have
    changed: `no-cache` doesn't mean `no-store`.
    """

    def __init__(
            self,
            repository: Repository,
            path: str | PurePosixPath,
            *,
            cache_control: str = "no-cache"
    ):
        self.repository = repository
        self.path = PurePosixPath(path)
        self.cache_control = cache_control

    def install(self, application):
        application.sinks[self.path] = self
        application.services.register_factory(
            BoundResources, self.needed_resources
        )

    def needed_resources(self):
        return BoundResources(self.path)

    def resolve(self, environ):
        try:
            path = parse_wsgi_path(environ["PATH_INFO"])
            info = self.repository.match(path.lstrip("/"))
        except KeyError:
            raise HTTPError(404)

        # The file may have changed since it was added to the repository.
        stats = info.filepath.stat()
        # Weak: this is not computed from the content.
        etag = ETag(f"{stats.st_mtime_ns:x}-{stats.st_size:x}", weak=True)
        last_modified = datetime.fromtimestamp(stats.st_mtime, timezone.utc)

        status = evaluate_conditions(
            Headers(environ), environ["REQUEST_METHOD"], etag, last_modified)
        if status == HTTPStatus.PRECONDITION_FAILED:
            # Without the headers below: a cache must not keep it.
            raise HTTPError(status)
        if status == HTTPStatus.NOT_MODIFIED:
            response = Response(status)
        else:
            response = FileWrapperResponse(info.filepath, headers={
                "Content-Length": str(stats.st_size),
                "Content-Type": info.content_type,
            })
        response.headers.etag = etag
        response.headers.last_modified = last_modified
        response.headers.cache_control = self.cache_control
        return response

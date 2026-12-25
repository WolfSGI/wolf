import pytest
from unittest.mock import Mock
from wolf.resolvers.traversing import PublicationRoot, Publisher
from wolf.app import Application
from wolf.app.middlewares import Protected
from wolf.app.request import Request
from wolf.resolvers.traversing import TraversingResolver
from wolf.app.response import Response


class Root(PublicationRoot, dict):
    pass


class Page:
    pass


@pytest.mark.parametrize("path, status", (
    ("/admin", 401),
    ("/public", 200),
    # The url was '/%2561dmin': the server decodes it, once.
    ("/%61dmin", 404),
))
def test_traversing_uses_the_path_that_is_protected(path, status):
    resolver = TraversingResolver()
    resolver.views.register(Page, "/")(
        lambda request, context: Response(200))
    app = Application(
        resolver=resolver,
        middlewares=(Protected(protected_urls={"/admin"}),))
    app.services.register_value(
        PublicationRoot, Root(admin=Page(), public=Page()))

    start_response = Mock()
    app({"REQUEST_METHOD": "GET", "PATH_INFO": path}, start_response)
    assert start_response.call_args.args[0].startswith(f"{status} ")


def test_publisher_name_with_a_percent():
    page = Page()
    request = Request({"PATH_INFO": "/100%25/view"})
    found, remaining = Publisher().publish(request, Root({"100%25": page}))
    assert found == page
    assert found.__path__ == "/100%25"
    assert remaining == "view"

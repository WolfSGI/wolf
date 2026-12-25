import pytest
from structlog.testing import capture_logs
from unittest.mock import Mock
from webtest.app import TestRequest as EnvironBuilder
from wolf.app import Application, pluggability
from wolf.app.nodes import Mapping
from wolf.app.pluggability import Installable, install_method
from wolf.resolvers.routing import RouteResolver


class App:
    pass


class OtherApp:
    pass


class ThirdApp:
    pass


class Plugin(Installable):

    def __init__(self):
        self.installed = []

    @install_method(_for=App)
    def on_app(self, application):
        self.installed.append(("on_app", application))

    @install_method(_for=(App, OtherApp))
    def on_both(self, application):
        self.installed.append(("on_both", application))


def test_install():
    plugin, app = Plugin(), App()
    plugin.install(app)
    assert plugin.installed == [("on_app", app), ("on_both", app)]


def test_install_is_restricted():
    plugin, app = Plugin(), OtherApp()
    with capture_logs() as logs:
        plugin.install(app)
    assert plugin.installed == [("on_both", app)]
    # The other method is not for this target: this is not a mistake.
    assert [log["log_level"] for log in logs] == ["debug"]

    plugin = Plugin()
    with capture_logs() as logs:
        plugin.install(ThirdApp())
    assert plugin.installed == []
    assert [log["log_level"] for log in logs] == ["warning"]


class Database:
    pass


@pytest.fixture
def example():
    """What the documentation of the module shows, executed."""
    lines = pluggability.__doc__.split("whose applications are", 1)[1]
    source = lines.split("::\n", 1)[1].split("\nA service is checked", 1)[0]

    def create_application(ping=None):
        application = Application(resolver=RouteResolver())
        application.services.register_factory(Database, Database, ping=ping)
        return application

    namespace = {"application": create_application()}
    namespace["mapping"] = Mapping({
        "/one": create_application(), "/two": create_application()})
    exec("if True:\n" + source, namespace)
    namespace["create_application"] = create_application
    return namespace


def get(node, path="/health"):
    start_response = Mock()
    body = b"".join(node(EnvironBuilder.blank(path).environ, start_response))
    return start_response.call_args.args[0], body


def failing_ping(database):
    raise OSError("a secret")


def test_documented_example(example):
    for node in (example["application"], example["mapping"]):
        assert get(node) == ("200 OK", b"OK")
    # It is on the mapping only.
    assert get(example["mapping"], "/one/health")[0] == "404 Not Found"


def test_documented_example_with_a_failure(example):
    failing = example["create_application"](ping=failing_ping)
    mapping = Mapping({
        "/one": example["create_application"](), "/two": failing})
    failing.use(example["Health"]())
    example["Health"]().install(mapping)
    for node in (failing, mapping):
        status, body = get(node)
        assert status == "503 Service Unavailable"
        assert body.endswith(b"Database is down.")

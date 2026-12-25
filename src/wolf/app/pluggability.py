"""The components, and how they are installed on an application.

Most of them have a single way to be installed: they override `install`, as
the services of wolf do::

    class Flash(Installable):

        def install(self, application):
            application.services.register_factory(SessionMessages, ...)


A component for several targets
-------------------------------

`install_method` is for a component that can be installed on several kinds of
objects, each one in its own way. This one tells a load balancer whether a
site works. It is installed on an application, or on a `Mapping` that groups
several of them, whose applications are then all checked::

    import svcs
    from kettu.exceptions import HTTPError
    from wolf.app import Application
    from wolf.app.nodes import Mapping, Node
    from wolf.app.pluggability import Installable, install_method
    from wolf.app.response import Response

    class Health(Installable, Node):

        def __init__(self, path="/health"):
            self.path = path
            self.registries = []

        def resolve(self, environ):
            for registry in self.registries:
                with svcs.Container(registry) as container:
                    for service in container.get_pings():
                        try:
                            service.ping()
                        except Exception:
                            raise HTTPError(503, f"{service.name} is down.")
            return Response(200, "OK")

        @install_method(_for=Application)
        def on_application(self, application):
            application.sinks[self.path] = self
            self.registries.append(application.services)

        @install_method(_for=Mapping)
        def on_mapping(self, mapping):
            self.registries.extend(
                node.services for node in mapping.values()
                if isinstance(node, Application))
            mapping[self.path] = self

    application.use(Health())     # /health
    Health().install(mapping)     # /health, for all the applications

A service is checked if it was registered with a `ping`. An application is
found by its class, or that of its parents: a subclass of `Health` can add a
method for its own kind of application, and keep these ones. All the methods
that accept the target are called, in the order of their names.
"""
import structlog
from fct_annotate import annotation


logger = structlog.get_logger("wolf.app.pluggability")


@annotation("install_method")
class install_method:
    _for: type | tuple[type]


class Installable:

    def install(self, application):
        """Call the methods decorated with `install_method` that accept this
        application.
        """
        installed = False
        for ann, func in install_method.find(self):
            if isinstance(application, ann["_for"]):
                logger.debug(f"Installation calls {func} on {application}.")
                func(application)
                installed = True
        if not installed:
            logger.warning(
                f"{self} has no method to be installed on {application}.")

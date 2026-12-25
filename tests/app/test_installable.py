from wolf.app.pluggability import Installable, install_method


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
    plugin.install(app)
    assert plugin.installed == [("on_both", app)]

    plugin = Plugin()
    plugin.install(ThirdApp())
    assert plugin.installed == []

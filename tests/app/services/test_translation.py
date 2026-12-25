import pytest
from structlog.testing import capture_logs
from vernacular import Translations
from vernacular.translate import Translator
from wolf.app import Application
from wolf.app.request import Request
from wolf.resolvers.routing import RouteResolver
from wolf.app.services.translation import Locale, TranslationService


@pytest.mark.parametrize("header, expected", (
    ("en", "en"),
    ("de, en;q=0.5", "en"),
    # Without a common language, or a preference: the first one.
    ("de", "fr"),
    ("", "fr"),
))
def test_locale(header, expected):
    app = Application(resolver=RouteResolver())
    app.use(TranslationService(
        translations=Translations(), accepted_languages=["fr", "en"]))
    request = Request({"HTTP_ACCEPT_LANGUAGE": header})
    with request.open(app.services), capture_logs() as logs:
        assert request.get(Locale) == expected
        assert isinstance(request.get(Translator), Translator)
    assert logs == []

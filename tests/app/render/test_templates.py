import pytest
from pathlib import Path
from wolf.rendering.templates import Templates


@pytest.fixture
def templates(tmp_path):
    (tmp_path / "views").mkdir()
    (tmp_path / "views" / "index.pt").write_text("<p>Index</p>")
    return Templates(tmp_path)


def test_templates_known(templates):
    assert "views/index" in templates
    assert list(templates) == ["views/index"]
    # It has not been loaded yet.
    assert not templates.cache

    template = templates["views/index"]
    assert templates.get("views/index") is template
    assert "views/index" in templates


def test_templates_unknown(templates):
    assert "views/unknown" not in templates
    assert templates.get("views/unknown") is None
    assert templates.get("views/unknown", "default") == "default"
    with pytest.raises(KeyError, match="Template not found: views/unknown."):
        templates["views/unknown"]


def test_templates_relative_path():
    # Next to this module, whatever the current directory.
    templates = Templates("resources")
    assert list(templates) == []
    with pytest.raises(FileNotFoundError, match=str(Path(__file__).parent)):
        Templates("unknown")


def test_templates_register_a_string(tmp_path):
    (tmp_path / "index.pt").write_text("<p>Index</p>")
    templates = Templates()
    templates.register(str(tmp_path))
    assert list(templates) == ["index"]

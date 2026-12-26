"""The examples of the documentation, executed.

Those of a page run in order, as a single module. An excerpt that can't run
alone is marked `py` instead of `python`: it is not executed.
"""
import re
import pytest
from pathlib import Path


DOCS = Path(__file__).parent.parent / "docs"
PAGES = sorted(DOCS.glob("*.md"))
LINK = re.compile(r"\]\(([^)#:]+\.(?:md|py))(?:#([^)]+))?\)")


def get_anchors(page):
    titles = re.findall(r"^#+ (.+)$", page.read_text(), re.M)
    return {
        re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")
        for title in titles}


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.stem)
def test_examples(page, tmp_path, monkeypatch):
    # Some of them write files.
    monkeypatch.chdir(tmp_path)
    text = page.read_text()
    namespace = {"__name__": f"docs_{page.stem}"}
    for block in re.finditer(r"^```python\n(.*?)^```", text, re.M | re.S):
        # An error is shown at its line in the page.
        line = text.count("\n", 0, block.start(1))
        code = compile("\n" * line + block[1], str(page), "exec")
        exec(code, namespace)


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.stem)
def test_links(page):
    for path, anchor in LINK.findall(page.read_text()):
        target = page.parent / path
        assert target.exists(), path
        if anchor:
            assert anchor in get_anchors(target), f"{path}#{anchor}"

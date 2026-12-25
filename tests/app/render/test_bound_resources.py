import pytest
from pathlib import Path
from wolf.app.render.html import BoundResources
from html_resources.library import Library
from html_resources.resources import InlineJSResource, JSResource


HERE = Path(__file__).parent.resolve()
RESOURCES = HERE / "resources"

STUPID_LAYOUT = """
<html>
  <head>
  </head>
  <body>
    <h1>My site</h1>
  </body>
</html>
"""


def test_bound_apply():
    store = Library.from_discovery("my_lib", RESOURCES)
    js_resource = store.bind('hello.js')
    css_resource = store.bind('example.css',
                              dependencies=[js_resource])

    bound = BoundResources("static")
    bound.add(css_resource)
    body = bound.apply(STUPID_LAYOUT)
    assert body == b"""
<html>
  <head>
  <script src="/static/my_lib/hello.js" integrity="sha256-yFZn6wscZfgJynmR6A9NFVN6HMNUwHhfE1TrMnJ2HPA="></script>
<link rel="stylesheet" href="/static/my_lib/example.css" integrity="sha256-ogCX0ULq8M9SOMyenKNy8HjkPNfr9lNokjg7i09IUBs=" />
</head>
  <body>
    <h1>My site</h1>
  </body>
</html>
"""

    body = bound.apply(STUPID_LAYOUT, base_uri="http://whatever/")
    assert body == b"""
<html>
  <head>
  <script src="http://whatever/static/my_lib/hello.js" integrity="sha256-yFZn6wscZfgJynmR6A9NFVN6HMNUwHhfE1TrMnJ2HPA="></script>
<link rel="stylesheet" href="http://whatever/static/my_lib/example.css" integrity="sha256-ogCX0ULq8M9SOMyenKNy8HjkPNfr9lNokjg7i09IUBs=" />
</head>
  <body>
    <h1>My site</h1>
  </body>
</html>
"""


@pytest.mark.parametrize("path", ("static", "/static", "/static/"))
@pytest.mark.parametrize("base_uri, expected", (
    ("http://localhost:8000", b"http://localhost:8000/static/"),
    ("http://localhost:8000/", b"http://localhost:8000/static/"),
    ("https://example.com/app", b"https://example.com/app/static/"),
))
def test_bound_apply_uri(path, base_uri, expected):
    store = Library.from_discovery("my_lib", RESOURCES)
    bound = BoundResources(path)
    bound.add(store.bind("hello.js"))
    bound.add(store.bind("example.css"))
    body = bound.apply(STUPID_LAYOUT, base_uri=base_uri)
    assert b'src="' + expected + b'my_lib/hello.js"' in body
    assert b'href="' + expected + b'my_lib/example.css"' in body


TOP = b'<script src="http://cdn/top.js"></script>\n'
BOTTOM = b'<script src="http://cdn/bottom.js"></script>\n'


@pytest.mark.parametrize("body, expected", (
    (
        "<head></head><body></body>",
        b"<head>" + TOP + b"</head><body>" + BOTTOM + b"</body>",
    ),
    ("<body></body>", b"<body>" + BOTTOM + b"</body>"),
    ("<head></head>", b"<head>" + TOP + b"</head>"),
    ("<p>partial</p>", b"<p>partial</p>"),
    ("", b""),
    # The first end of the head, and the last end of the body.
    (
        "</head></body></head></body>",
        TOP + b"</head></body></head>" + BOTTOM + b"</body>",
    ),
    (
        "<head><script>'</body>'</script></head><body></body>",
        b"<head><script>'</body>'</script>" + TOP + b"</head><body>"
        + BOTTOM + b"</body>",
    ),
    ("</body></head>", BOTTOM + b"</body>" + TOP + b"</head>"),
    ("<head>\u00e9</head>", b"<head>\xc3\xa9" + TOP + b"</head>"),
))
def test_bound_apply_top_and_bottom(body, expected):
    bound = BoundResources("static")
    bound.add(JSResource("top.js", root="http://cdn"))
    bound.add(JSResource("bottom.js", root="http://cdn", bottom=True))
    assert bound.apply(body) == expected
    assert bound.apply(body.encode()) == expected


def test_bound_apply_bottom_only():
    bound = BoundResources("static")
    bound.add(JSResource("bottom.js", root="http://cdn", bottom=True))
    assert bound.apply("<head></head><body></body>") == (
        b"<head></head><body>" + BOTTOM + b"</body>")


def test_bound_apply_inline_with_closing_tag():
    bound = BoundResources("static")
    bound.add(InlineJSResource("'</body>'"))
    bound.add(JSResource("bottom.js", root="http://cdn", bottom=True))
    assert bound.apply("<head></head><body></body>") == (
        b"<head><script>'</body>'</script>\n</head><body>"
        + BOTTOM + b"</body>")


@pytest.mark.parametrize("body", ("<body>\u00e9</body>", b"<body>\xc3\xa9</body>"))
def test_bound_apply_without_resources(body):
    assert BoundResources("static").apply(body) == b"<body>\xc3\xa9</body>"

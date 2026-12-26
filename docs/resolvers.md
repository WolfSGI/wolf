# Resolvers

The resolver of an application finds the view of a request, and calls it. wolf
has three of them:

| Resolver | How it finds the view | Suits |
|----------|-----------------------|-------|
| [`RouteResolver`](#routeresolver) | by the path alone | most applications. Start with it |
| [`TrajectResolver`](#trajectresolver) | the path gives an object, made by a factory, then a view for its class | the objects of a SQL database |
| [`TraversingResolver`](#traversingresolver) | the path is followed from object to object, then a view for the class of the last one | a tree of objects, like the ZODB |

With the last two, the object that was found is the *context* of the view. What
depends on it, such as the permissions, the menu or the links, can be written
once for each class of object, instead of once for each URL.

## What they have in common

```python
from webtest import TestApp
from wolf.app import Application
from wolf.app.response import Response
from wolf.resolvers.routing import RouteResolver, Router


routes = Router()


@routes.register("/")
def index(request):
    return Response.html("<p>Hello</p>")


app = Application(resolver=RouteResolver(router=routes))
client = TestApp(app)
assert client.get("/").text == "<p>Hello</p>"
```

### Registering a view

The three resolvers register their views with the same arguments. Those of a
context come after its class: `views.register(Folder, "/edit", ...)`.

| Argument       | Default   | |
|----------------|-----------|---|
| `path`         | required  | with [variables](#the-paths) |
| `methods`      | `["GET"]` | a list of HTTP methods |
| `pipeline`     | `None`    | the [middlewares](middlewares.md#for-some-views-only) of this view |
| `name`         | `None`    | to make its URL |
| `requirements` | `None`    | the [conditions](#requirements) to use this view |
| `priority`     | `0`       | the highest one is tried first |

`register` gives back what it received, untouched: a view can be registered
several times, and called in a test like any function.

### What a view is

- **A function**, as above.
- **A class with a `__call__`**, for a view with some helpers.
- **An `APIView`**: a class whose methods have the name of the HTTP methods.
  Don't give `methods` then.

```python
from wolf.resolvers import APIView


@routes.register("/notes", name="notes")
class Notes(APIView):

    def GET(self, request):
        return Response.json([])

    def POST(self, request):
        return Response.redirect(request.url_for("notes"))


client.get("/notes", status=200)
client.post("/notes", status=303)
```

**A class is instantiated once, when it is registered**, without arguments. The
instance is shared by all the requests: don't put anything about a request in
its attributes.

A view returns a `Response`. The [decorators of the rendering](rendering.md)
make it from a string or a dict.

### HTTP methods

A HEAD is answered by the view for GET, without the body, unless it has its
own. A method that nothing answers to is a 405, with the `Allow` header:

```python
answer = client.put("/notes", status=405)
assert answer.headers["Allow"] == "GET, HEAD, POST"
client.get("/unknown", status=404)
```

### The paths

They are those of [autorouting](https://pypi.org/project/autorouting/):

| Variable    | Accepts                          |
|-------------|----------------------------------|
| `{x}`       | anything but a slash             |
| `{x:digit}` | digits                           |
| `{x:alpha}` | letters from a to z              |
| `{x:alnum}` | letters, digits and underscores  |
| `{x:uuid}`  | a UUID                           |
| `{x:path}`  | anything, including slashes      |
| `{x:any}`   | the same, or nothing             |
| `{x:\d{4}}` | a regular expression, alone in its segment |

The most specific path is used, whatever the order of registration: `/user/me`
is preferred to `/user/{uid}`. The values are always strings, already decoded.

### `Params` and `Extra`

These are two services, both dicts, that belong to the request:

- `Params` has the variables of the path. `request.route.params` has them too.
  A step of a pipeline can add others.
- `Extra` has what the requirements are checked against. It always has the
  `request`. A middleware can add something, before the view is chosen.

```python
from wolf.resolvers import Params


@routes.register("/archive/{year:digit}/{path:path}")
def archive(request):
    return Response.json(request.get(Params))


assert client.get("/archive/2026/a/b").json == {"year": "2026", "path": "a/b"}
```

### Requirements

Several views can share a path. The requirements choose between them: a dict
whose keys are those of `Extra`, and whose values have a `matches(value)`
method. A view is used if all of them match.

Here, the format that the client prefers:

```python
from kettu.exceptions import HTTPError


class Produces:
    error = HTTPError(406)

    def __init__(self, mimetype):
        self.mimetype = mimetype

    def matches(self, request):
        return request.headers.accept.negotiate([self.mimetype]) is not None


@routes.register("/report", requirements={"request": Produces("text/html")})
def html_report(request):
    return Response.html("<p>42</p>")


@routes.register(
    "/report", requirements={"request": Produces("application/json")})
def json_report(request):
    return Response.json(42)


def get_report(accept, **options):
    return client.get("/report", headers={"Accept": accept}, **options)


assert get_report("text/html").text == "<p>42</p>"
assert get_report("application/json").json == 42
get_report("image/png", status=406)
```

If no view matches, this is a 404, unless the requirement has an `error`: it
tells what its refusal means.

The views are tried by priority, then from the one with the most requirements
to the one with the fewest. Two views that have the same requirements and the
same priority are refused with a `ValueError`. The matchers of
[PyHamcrest](https://pypi.org/project/PyHamcrest/) can be used as they are.

### The URL of a view

Give a name to a view, and never write its URL anywhere else. With any
resolver, `request.url_for` returns the absolute URL, and `resolver.path_for`
the path inside the application. Their arguments depend on the resolver. The
variables are checked and encoded, and those that are not in the path go to the
query.

A missing variable is a `KeyError`, and a wrong one a `ValueError`.

### Merging

A module can have its own registry, and the application merges them with `|`,
or `|=` for its own:

```python
others = Router()


@others.register("/contact", name="contact")
def contact(request):
    return Response.html("<p>Contact</p>")


app.resolver.router |= others
client.get("/contact")
```

Whole resolvers can be merged too.

- A name belongs to a single path: the same name for two paths is a `NameError`.
- Two views for the same path and the same method need different requirements or
  different priorities. Otherwise, the second one would never be used: this is a
  `ValueError`, when it is registered as well as when it is merged.

## `RouteResolver`

The path is enough to find the view, which is called with the request alone.
All the above is about it. `Router` has the routes: it is
`app.resolver.router`.

The URL of a view is `request.url_for(name, **variables)`:

```python
@app.resolver.router.register("/tag/{name}", name="tag")
def tag(request):
    return Response.json(request.url_for("tag", name="a b", page=2))


assert client.get("/tag/any").json == "http://localhost/tag/a%20b?page=2"
```

A view that needs an object loads it by itself. When several views need the
same one, a step of their pipeline can load it, and give it as their context:
see `with_folder` in the
[routing example](https://github.com/WolfSGI/WolfExamples/blob/main/routing/folder.py).

## `TrajectResolver`

The path is read in two steps. *Factories* make the object from the beginning
of the path, then a *view* of the class of this object is found with what
remains:

```
/folders/1/documents/a/edit
└────────┘                    Application → Folder
          └──────────┘        Folder      → Document
                      └───┘   the view of Document
```

```python
from wolf.resolvers.traject import (
    ContextRegistry, TrajectResolver, ViewRegistry)


class Folder:

    def __init__(self, uid, documents):
        self.uid = uid
        self.documents = documents


class Document:

    def __init__(self, uid, text):
        self.uid = uid
        self.text = text


FOLDERS = {"1": Folder("1", {"a": Document("a", "Some text")})}

contexts = ContextRegistry()
views = ViewRegistry()


@contexts.register(Application, "/folders/{folder_id}")
def get_folder(request, root, *, folder_id) -> Folder:
    return FOLDERS.get(folder_id)


@contexts.register(Folder, "/documents/{document_id}")
def get_document(request, folder, *, document_id) -> Document:
    return folder.documents.get(document_id)


@views.register(Application, "/", name="view")
def home(request, *, context):
    return Response.html("<p>Welcome</p>")


@views.register(Folder, "/", name="view")
def view_folder(request, *, context):
    return Response.json([
        request.url_for(context, "view", target=document, document_id=uid)
        for uid, document in context.documents.items()])


@views.register(Document, "/", name="view")
def view_document(request, *, context):
    return Response.json(context.text)


@views.register(Document, "/edit", name="edit")
def edit_document(request, *, context):
    return Response.json(request.url_for(context, "edit"))


library = Application(
    resolver=TrajectResolver(contexts=contexts, views=views))
client = TestApp(library)

client.get("/")
assert client.get("/folders/1").json == [
    "http://localhost/folders/1/documents/a"]
assert client.get("/folders/1/documents/a").json == "Some text"
assert client.get("/folders/1/documents/a/edit").json == (
    "http://localhost/folders/1/documents/a/edit")
```

### The factories

A factory is registered for the class it starts from. The root is the
`Application`. It receives the request, the parent, and the variables of its
path by name.

- **Its return annotation is required**: this is how the URLs are found back. If
  it returns objects of several classes, announce them all:
  `-> Folder | Document`. The annotations of a factory are evaluated when it is
  registered, even with `from __future__ import annotations`: a name that is
  only imported under `TYPE_CHECKING` is a `NameError`.
- Without an object, it returns `None`: this is a 404. It can also raise a
  `HTTPError`.

```python
client.get("/folders/2", status=404)
client.get("/folders/1/documents/b", status=404)
```

The longest path is tried first. A factory is only used if what it accepts is
at the beginning of the path.

### A factory for several classes

As for the views, a class has the factories of its parents. A factory that is
registered for a base class is thus used at every level, without being written
again:

```python
class Commentable:
    pass


class Album(Commentable):
    pass


class Photo(Commentable):
    pass


class Comment:
    pass


gallery = Application(resolver=TrajectResolver())
contexts = gallery.resolver.contexts


@contexts.register(Application, "/albums/{album_id}")
def get_album(request, root, *, album_id) -> Album:
    return Album()


@contexts.register(Album, "/photos/{photo_id}")
def get_photo(request, album, *, photo_id) -> Photo:
    return Photo()


@contexts.register(Commentable, "/comments/{comment_id}")
def get_comment(request, parent, *, comment_id) -> Comment:
    return Comment()


@gallery.resolver.views.register(Commentable, "/", name="view")
def view_commentable(request, *, context):
    return Response.json(request.url_for(
        context, "view", target=Comment(), comment_id="9"))


@gallery.resolver.views.register(Comment, "/", name="view")
def view_comment(request, *, context):
    return Response.json(context.__parent__.__class__.__name__)


client = TestApp(gallery)
assert client.get("/albums/1").json == (
    "http://localhost/albums/1/comments/9")
assert client.get("/albums/1/photos/2").json == (
    "http://localhost/albums/1/photos/2/comments/9")
assert client.get("/albums/1/comments/9").json == "Album"
assert client.get("/albums/1/photos/2/comments/9").json == "Photo"
```

### The views of a class

A view is called with the request, and with the `context` by name. It is looked
for with the class of the context, then with its parents: a view of `object` is
a view of everything. A more specific class has the last word.

```python
@views.register(object, "/class", name="class")
def show_class(request, *, context):
    return Response.json(context.__class__.__name__)


client = TestApp(library)
assert client.get("/class").json == "Application"
assert client.get("/folders/1/class").json == "Folder"
```

### The URLs

`request.url_for(source, name, target=None, parent=None, **variables)`:

| To have the URL of... | |
|-----------------------|---|
| a view of the context | `url_for(context, "edit")` |
| an object below the context | `url_for(context, "view", target=document, document_id="a")` |
| any object, from the root | `url_for(app, "view", target=document, folder_id="1", document_id="a")` |
| another object of the same class, next to the context | `url_for(context, "view", target=other, document_id="b")` |
| an object inside another one | `url_for(context, "view", target=document, parent=folder, document_id="a")` |

The variables are those of the contexts, from the source to the target, then
those of the view. Only the class of the target matters: an object that was not
in the path of the request knows nothing about where it is.

```python
path_for = library.resolver.path_for

assert path_for(
    library, "view", target=Document("b", ""), folder_id="1", document_id="b"
) == "/folders/1/documents/b"
```

The URL is found by following the factories, from the class of the source to the
class of the target. When several ways lead to it, the one with the fewest
factories is used. From the root, a comment of the gallery is thus the one of an
album: only `parent` tells that it is in a photo.

A factory that announces a base class leads to the objects of its subclasses,
but not to what is below them: their own factories are not known from the base
class. Announce these subclasses instead.

## `TraversingResolver`

The objects already know what they contain. The path is followed from one to the
next, starting from the `PublicationRoot`, a service that you register:

```python
from wolf.resolvers.traversing import PublicationRoot, TraversingResolver


class Section(dict):
    """It contains other sections, and pages."""


class Page:

    def __init__(self, text):
        self.text = text


root = Section(news=Section(first=Page("Hello")))

wiki = Application(resolver=TraversingResolver())
wiki.services.register_value(PublicationRoot, root)


@wiki.resolver.views.register(Section, "/", name="view")
def view_section(request, *, context):
    return Response.json(sorted(context))


@wiki.resolver.views.register(Page, "/", name="view")
def view_page(request, *, context):
    return Response.json([context.text, request.url_for(context, "view")])


client = TestApp(wiki)
assert client.get("/").json == ["news"]
assert client.get("/news").json == ["first"]
assert client.get("/news/first").json == [
    "Hello", "http://localhost/news/first"]
client.get("/news/unknown", status=404)
```

There is no factory, and no depth to declare. When a name leads to nothing, what
remains of the path is for the views, which are the same as those of
[`TrajectResolver`](#the-views-of-a-class). An object that has the name of a view
thus hides this view.

With a database, `PublicationRoot` is registered with a factory, which asks for
the connection: see the
[zodb example](https://github.com/WolfSGI/WolfExamples/tree/main/zodb).

### Consumers

A *consumer* tells how to go from an object to the next one. It is registered
for a class, and this is what makes traversing powerful: each kind of object is
free to understand the path in its own way.

By default, there is a single one, for all the objects: `ItemConsumer`, which
looks for `obj[name]`. A blog can add its own for its posts, found by year, and
leave the rest as it is:

```python
from wolf.resolvers.consumers import (
    NOT_FOUND, BaseConsumer, ConsumerRegistry, base_consumers)
from wolf.resolvers.traversing import Publisher


class Blog:

    def __init__(self, posts):
        self.posts = posts


class Year(dict):
    pass


blog_consumers = ConsumerRegistry()


@blog_consumers.register((Blog,), order=1)
class YearConsumer(BaseConsumer):

    def resolve(self, obj, name, request):
        if name not in obj.posts:
            return NOT_FOUND
        return Year(obj.posts[name])


root["blog"] = Blog({"2026": {"wolf": Page("A framework")}})
wiki.resolver.publisher = Publisher(base_consumers | blog_consumers)
assert client.get("/blog/2026/wolf").json == [
    "A framework", "http://localhost/blog/2026/wolf"]
```

- `resolve(obj, name, request)` returns the next object, or `NOT_FOUND`. The
  next consumer is then tried.
- `self.context` is the object it was created for: the same as `obj`.
- The consumers of an object are tried by `order`. The default one has `999`.
- To consume several names at once, override
  `__call__(request, obj, stack)`. It returns whether something was found, the
  object, and what remains of the stack, a `deque` of names.

Registering in `base_consumers` itself works too, for all the applications of
the process.

### The URLs

The URL of a view is `request.url_for(context, name, **variables)`.

The context of a view knows its path. **Another object doesn't**: the consumers
can find it by any name. A view that knows where it is says it with `Located`:

```python
from wolf.resolvers import Located


@wiki.resolver.views.register(Section, "/links", name="links")
def links(request, *, context):
    children = (
        Located(child, parent=context, path=f"/{name}", id=name)
        for name, child in context.items())
    return Response.json([
        request.url_for(child, "view") for child in children])


assert client.get("/news/links").json == ["http://localhost/news/first"]
```

An object that is not located is taken for the root.

## `Located`

With the last two resolvers, the context is a `Located`: a transparent proxy of
the object, which adds where it was found. The object is not modified: it may be
shared, or persistent.

| Attribute     | |
|---------------|---|
| `__parent__`  | the previous object of the path, located too, or the root |
| `__path__`    | the path from the root, decoded |
| `__id__`      | its name, with traversing. `None` with traject |
| `__wrapped__` | the object itself |

It behaves like the object: `isinstance` and `context.__class__` give its class.
Only `type(context)` and `is` tell the difference. Use `context.__wrapped__` if
a library needs the object itself.

## Writing a resolver

A resolver has a `resolve(request)` method, which returns the response. With a
`path_for`, `request.url_for` works too:

```python
from wolf.resolvers import URIResolver


class SinglePage(URIResolver):

    def __init__(self, view):
        self.view = view

    def resolve(self, request):
        return self.view(request)

    def path_for(self, path="/"):
        return path


single = TestApp(Application(resolver=SinglePage(
    lambda request: Response.json(request.url_for("/any")))))
assert single.get("/some/path").json == "http://localhost/any"
```

## API

### `wolf.resolvers`

- `URIResolver`: the contract of a resolver.
- `APIView`: the parent of the views with a method for each HTTP method.
- `Located(wrapped, *, parent, path, id=None)`: an object, and where it is. If
  the parent is located, its path comes before.
- `Params`, `Extra`: the two services described above.

### `wolf.resolvers.routing`

- `RouteResolver(*, router=...)`
- `RouteResolver.path_for(name, **variables)`: the path, or `None` if the name
  is unknown. `request.url_for` then raises a `LookupError`.
- `Router`: the routes. `register(path, methods=None, pipeline=None, name=None, requirements=None, priority=0)`
  is a decorator.

### `wolf.resolvers.traject`

- `TrajectResolver(*, contexts=..., views=...)`
- `TrajectResolver.path_for(source, name, target=None, parent=None, **variables)`:
  a `LookupError` is raised if there is no such view, or nothing that leads to
  the target.
- `ContextRegistry`: the factories. `register(root, path, ...)` is a decorator.
  Keep the default `methods`: the same factories are used for all the methods of
  HTTP.
- `ViewRegistry`: the views, by class. `register(cls, path, ...)` is a
  decorator. It is also the one of `TraversingResolver`.
- `ViewRegistry.call(request, context, path)`: find the view of a context, and
  answer with it. Useful in a resolver of your own.
- `ContextNotFound`: there is no object for a path. The resolver turns it into a
  404.

### `wolf.resolvers.traversing`

- `TraversingResolver(*, publisher=..., views=...)`
- `TraversingResolver.path_for(context, name, **variables)`: a `LookupError` is
  raised if there is no such view.
- `Publisher(consumers=base_consumers)`: follows the path.
- `PublicationRoot`: the class under which the root is registered. The root
  doesn't have to inherit from it.

### `wolf.resolvers.consumers`

- `BaseConsumer`: write `resolve(obj, name, request)`.
- `ConsumerRegistry`: `register((cls,), order=...)` is a decorator.
- `base_consumers`: the default registry, with `ItemConsumer`.
- `NOT_FOUND`: what a consumer returns when it finds nothing.

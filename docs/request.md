# Request

A `Request` is what the client sent, and the way to the services that help to
answer it. A view receives it as its first argument.

```python
from webtest import TestApp
from wolf.app import Application
from wolf.app.response import Response
from wolf.resolvers.routing import RouteResolver


app = Application(resolver=RouteResolver())
client = TestApp(app)


@app.resolver.router.register("/search")
def search(request):
    page = request.query.as_int("page", 1)
    return Response.json({"q": request.query.get("q"), "page": page})


assert client.get("/search?q=wolf&page=2").json == {"q": "wolf", "page": 2}
assert client.get("/search?q=wolf").json == {"q": "wolf", "page": 1}
```

## Concepts

### Nothing is read in advance

A request is only a view of the WSGI environ. The query, the headers and the
body are parsed when they are first asked for, then kept. A view that doesn't
use the body doesn't pay for it.

This is also when a malformed value is found. The parsers raise a
`ParsingException`, which becomes a 400. You don't have to handle it:

```python
client.get("/search?q=wolf&page=two", status=400)
```

### The request and its services

A request is *bound* to the services of the application while it is being
answered. `request.get` gives one, by its class:

```python
from wolf.app.request import Request


@app.resolver.router.register("/whoami")
def whoami(request):
    assert request.get(Request) is request
    assert request.get(Application) is app
    return Response.html("me")


client.get("/whoami")
```

A missing service is an error, unless a default is given:
`request.get(User, default=None)`.

Outside of the binding, `request.get` raises a `RuntimeError`. This concerns
the `on_request` event, which comes before, and what is read after the
response: a stream or a finisher. See
[streaming a response](services.md#streaming-a-response).

### The body

`request.data` is a `Data`, a named tuple with two attributes: `form` and
`json`. The one that doesn't correspond to the Content-Type is `None`.

```python
@app.resolver.router.register("/people", methods=["POST"])
def create_person(request):
    if request.data.json is not None:
        return Response.json({"received": request.data.json})
    return Response.json({"received": request.data.form})


assert client.post_json("/people", {"name": "Ana"}).json == {
    "received": {"name": "Ana"}}
assert client.post("/people", "tag=a&tag=b").json == {
    "received": [["tag", "a"], ["tag", "b"]]}
```

**A form is a list of pairs, not a dict**: the same name can come several
times, as with checkboxes, and the order matters to some libraries.

In a multipart form, an uploaded file is a file object, with a `filename`, a
`content_type` and a `size`. The client chooses the name and the type: don't use
this name as a path.

```python
@app.resolver.router.register("/upload", methods=["POST"])
def upload(request):
    (field, file), = request.data.form
    return Response.json(
        [field, file.filename, file.content_type, len(file.read())])


answer = client.post("/upload", upload_files=[("doc", "a.txt", b"Hello")])
assert answer.json == ["doc", "a.txt", "text/plain", 5]
```

Three limits protect the server:

- the body can't be larger than 10 MiB, files included: this is a 413;
- the charset must be one of those of the browsers;
- an unknown Content-Type is a 400.

The first two can be changed, and a type can be added: see
[the parsers](#the-parsers).

### The path

`request.path` is decoded, and starts after the application. The prefix under
which it is installed is `request.root_path`:

| For `https://example.com/shop/a%20b?page=2` | with the application under `/shop` |
|---------------------------|----------------------------------------|
| `request.path`            | `/a b`                                 |
| `request.root_path`       | `/shop`                                |
| `request.application_uri` | `https://example.com/shop`             |
| `request.uri()`           | `https://example.com/shop/a%20b?page=2`|

Never write a prefix in a view: use `application_uri`, or `url_for`.

`request.url_for` gives the absolute URL of a view, by its name. Its arguments
depend on the [resolver](resolvers.md):

```python
@app.resolver.router.register("/people/{uid}", name="person")
def person(request):
    return Response.json(request.url_for("person", uid="a b", tab="mails"))


assert client.get("/people/1").json == (
    "http://localhost/people/a%20b?tab=mails")
```

The host of these URLs is the one that the client sent: in production, list
those you accept with [`TrustedHosts`](middlewares.md#trustedhosts).

## Validating some JSON

`wolf.json` has a JSON Schema, which is an immutable dict. Its errors are
gathered in a `JSONValidationError`. What to answer is up to you:

```python
from kettu.exceptions import HTTPError
from wolf.json import JSONSchema, JSONValidationError


schema = JSONSchema({
    "type": "object",
    "properties": {"age": {"type": "integer", "minimum": 18}},
    "required": ["age"],
})


@app.resolver.router.register("/register", methods=["POST"])
def register(request):
    try:
        schema.validate(request.data.json)
    except JSONValidationError as exc:
        raise HTTPError(422, "\n".join(err.message for err in exc.errors))
    return Response.json({"registered": True}, status=201)


client.post_json("/register", {"age": 20}, status=201)
client.post_json("/register", {"age": 2}, status=422)
```

## The parsers

`BodyParser` is a dict: a parser for each Content-Type. wolf has three of them:
`application/json`, `application/x-www-form-urlencoded` and
`multipart/form-data`.

To change them, make your own from `parser`, the one of wolf, and give it to
your class of request:

```python
from kettu.datastructures import Data
from wolf.app.parsers import BodyParser, parser


body_parser = BodyParser(parser, max_size=50 * 1024 * 1024)


@body_parser.register("text/csv")
def csv_parser(body, bodies, /, charset="utf-8", **options):
    lines = body.read().decode(charset).splitlines()
    return Data(json=[line.split(",") for line in lines])


class ImportRequest(Request):
    body_parser = body_parser


importer = Application(resolver=RouteResolver(), request_cls=ImportRequest)


@importer.resolver.router.register("/", methods=["POST"])
def import_rows(request):
    return Response.json(len(request.data.json))


answer = TestApp(importer).post(
    "/", "a,1\nb,2", content_type="text/csv; charset=utf-8")
assert answer.json == 2
```

A parser receives:

- the body, a file that can't be read beyond its limits;
- the `BodyParser` that calls it, for its `charsets` for example;
- by name, the parameters of the Content-Type. Accept those you don't know with
  `**options`.

It returns a `Data`. A `ValueError` becomes a 400, with its message: don't put
in it something the client should not know.

Changing `wolf.app.parsers.parser` itself would work too, but for all the
applications of the process.

## API

### `wolf.app.request.Request`

`Request(environ)`. To have your own, inherit from it and use
`Application(request_cls=MyRequest)`.

| Attribute of the class | |
|------------------------|---|
| `response_cls`  | the class of the responses, `Response` by default |
| `body_parser`   | the `BodyParser` that reads the body |

| Attribute          | Type                       | |
|--------------------|----------------------------|---|
| `environ`          | `dict`                     | the WSGI environ |
| `method`           | `str`                      | `GET` if the server gave nothing |
| `path`             | `str`                      | decoded, without the prefix |
| `root_path`        | `str`                      | the prefix, encoded, or an empty string |
| `application_uri`  | `str`                      | the absolute URL of the application, without a final slash |
| `scheme`           | `str`                      | `http` or `https` |
| `host`             | `tuple[str, int \| None]`  | the name and the port |
| `domain`           | `str`                      | the name alone |
| `remote_addr`      | `str`                      | the address of the client, or of the proxy: see [`ProxyMiddleware`](middlewares.md#proxymiddleware) |
| `querystring`      | `str`                      | as it was received |
| `query`            | `Query`                    | parsed |
| `headers`          | `Headers`                  | see below |
| `cookies`          | `Cookies \| None`          | the same as `headers.cookies` |
| `content_type`     | `ContentType \| None`      | the same as `headers.content_type` |
| `body`             | a binary file              | as the server gives it, **without any limit** |
| `body_length`      | `int \| None`              | what can be read from `body`. `None`: up to its end |
| `data`             | `Data`                     | the parsed body, empty without a Content-Type |
| `services`         | `RequestContainer \| None` | its [container](services.md#requestcontainer), while it is bound |
| `route`            | `MatchedRoute \| None`     | `None` until the resolver finds it |

- `get(cls, *, default=...)`: the service of this class. Without a default, a
  missing one raises a `ServiceNotFoundError`.

- `url_for(*args, **kwargs)`: the absolute URL of a view, with the `path_for`
  of the resolver. An unknown view raises a `LookupError`.

- `uri(include_query=True)`: the absolute URL of this request.

- `bind(registry)`: a context manager that gives some services to the request,
  and closes them at the end. `Application` does it for you: you only need it
  in a stream, or in a test.

### Query

`request.query` is a mapping of [kettu](https://github.com/WolfSGI/kettu).
`get(name, default=None)` returns the first value and `getlist(name)` all of
them. `as_int`, `as_float` and `as_bool` convert the first one: a malformed
value is a 400. **Without a default, a missing one is a `KeyError`, hence a
500**: give one, or check first.

### Headers

`request.headers` has an attribute for the most common headers, parsed:

- `accept` and `accept_language`, with a `negotiate(candidates)` method;
- `authorization`, `content_length`, `content_type`, `cookies`, `host`,
  `origin`, `range`;
- `if_match`, `if_none_match`, `if_range`, `if_modified_since`,
  `if_unmodified_since`.

`request.headers.get("X-Any-Header")` gives any other one, as it was received.
A missing header is `None`, but `accept` and `accept_language`: without them,
the client accepts anything, and `negotiate` returns the first candidate.

```python
@app.resolver.router.register("/negotiate")
def negotiate(request):
    kind = request.headers.accept.negotiate(["text/html", "application/json"])
    if kind is None:
        raise HTTPError(406)
    return Response.html(kind)


accept = {"Accept": "application/json, text/html;q=0.5"}
assert client.get("/negotiate", headers=accept).text == "application/json"
client.get("/negotiate", headers={"Accept": "image/png"}, status=406)
```

### `wolf.app.parsers`

- `BodyParser(parsers=(), *, charsets=WEB_CHARSETS, max_size=10 MiB)`: `max_size` is in bytes. `None` removes the limit.

- `BodyParser.register(mimetype)`: decorate a parser. The parser of the same
  type is replaced.

- `BodyParser.allow_charset(charset)`: accept one more charset, in the body and
  in the parts of a form. An unknown one is a `ValueError`.

- `BodyParser.parse(body, content_type, length=None)`: the `Data` of a body.

- `MAX_BODY_SIZE`: the default limit: 10 MiB.

- `parser`: the `BodyParser` of wolf, used by default.

### `wolf.abc.request.RequestProtocol`

The contract of a request, for a package that has to work with any class of
request. Middlewares are annotated with it.

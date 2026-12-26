# Nodes

A node is a WSGI application that finds another one, and lets it answer. An
`Application` finds a view, and a `Mapping` finds an application. They can be
nested, and mixed with the applications of other frameworks.

```python
from webtest import TestApp
from wolf.app import Application
from wolf.app.nodes import Mapping
from wolf.app.response import Response
from wolf.resolvers.routing import RouteResolver


blog = Application(resolver=RouteResolver())
shop = Application(resolver=RouteResolver())
site = Mapping({"/": blog, "/shop": shop})


@blog.resolver.router.register("/about")
def about(request):
    return Response.json(["blog", request.path, request.root_path])


@shop.resolver.router.register("/cart")
def cart(request):
    return Response.json(["shop", request.path, request.root_path])


client = TestApp(site)
assert client.get("/about").json == ["blog", "/about", ""]
assert client.get("/shop/cart").json == ["shop", "/cart", "/shop"]
```

## Concepts

### `Application`

An application gathers what you give it:

| Argument      | Default          | |
|---------------|------------------|---|
| `resolver`    | required         | finds the view of a request: see [the resolvers](resolvers.md) |
| `middlewares` | `()`             | run around the views: see [the middlewares](middlewares.md) |
| `services`    | a new registry   | see [the services](services.md) |
| `sinks`       | an empty `Mapping` | some WSGI applications that answer first |
| `events`      | new ones         | what it announces |
| `request_cls` | `Request`        | your own [class of request](request.md) |

They are given by name. The middlewares are assembled at the first request:
changing the list after has no effect.

The [README](../README.md#the-path-of-a-request) tells what happens to a
request, step by step.

### The sinks

A sink is a WSGI application that answers under a path, before the request is
created: without the middlewares, the services, nor the `on_request` event. This
is how the static files are served. It suits what is public and doesn't need the
application:

```python
def version(environ, start_response):
    start_response("200 OK", [("Content-Type", "text/plain")])
    return [b"1.0"]


blog.sinks["/version"] = version
assert client.get("/version").text == "1.0"
```

### `Mapping`

A `Mapping` is a dict of WSGI applications, by path. The longest path wins, and
a name is always whole: `/shop` doesn't match `/shopping`. An unknown path is a
404, unless there is something under `/`.

`admin`, `/admin` and `/admin/` are the same key. The path that was found goes
from `PATH_INFO` to `SCRIPT_NAME`, as WSGI expects: the URLs of the inner
application are right without telling it where it is.

Each application keeps its own services, middlewares and events. To wrap them
all, use a [WSGI middleware](middlewares.md#the-wsgi-middlewares).

### The errors

A node turns the errors into responses:

| Error                              | Response |
|------------------------------------|----------|
| `HTTPError`                        | its status, its body and its headers |
| `ContentTooLarge`                  | a 413 |
| `ParsingException`                 | a 400: the client sent something malformed |
| any other one                      | a 500, given by `handle_exception` |

The first three are expected: they are only logged as `debug`, by
`Application`. The last one is logged as `critical`, with its traceback, and
the client is not told about it.

Override `handle_exception` to answer something else. This one tells the
visitor what to do:

```python
from wolf.app.nodes import error_response


class Shop(Application):

    def handle_exception(self, exc_info, environ):
        super().handle_exception(exc_info, environ)
        return error_response(
            500, "<p>Something went wrong. We were told.</p>",
            {"Content-Type": "text/html; charset=utf-8"})


broken = Shop(resolver=RouteResolver())


@broken.resolver.router.register("/")
def index(request):
    raise RuntimeError("Something the client must not know.")


assert "We were told" in TestApp(broken).get("/", status=500).text
```

The parent's method logs the error and sends `on_error`: keep the call. The
services are closed at this point. If it returns `None`, the error is raised
again, for the node or the server that called this one. This is useful in a
debugger, or for a server that shows the errors.

To answer to some errors of your own, in the views, a
[middleware](middlewares.md#writing-a-middleware) is simpler.

### The events

An application announces four things, with the signals of
[blinker](https://blinker.readthedocs.io/). It is the sender of each of them:

| `app.events.lifecycle` | When | Argument |
|------------------------|------|----------|
| `on_init`     | before the first request. **You send it**, when you start the server | |
| `on_request`  | a request was created. Its services are not available yet | `request` |
| `on_response` | the view and the middlewares gave a response. The services are still open | `response` |
| `on_error`    | an unexpected error became a 500. The services are closed | `exc_info` |

```python
errors = []


@broken.events.lifecycle.on_error.connect
def remember_error(application, exc_info):
    errors.append(str(exc_info[1]))


TestApp(broken).get("/", status=500)
assert errors == ["Something the client must not know."]
```

- `on_init` is for the components that have something to prepare: `wolf_sql`
  creates its tables. Send it once, before you start the server:
  `app.events.lifecycle.on_init.send(app)`.
- An error in `on_response` makes the request fail: the SQL session is not
  committed. But the HTTP session is already saved.
- A `HTTPError` is an answer: `on_error` is not sent.
- **A signal doesn't keep its receivers alive.** A function of a module is fine.
  For a lambda, a function made in another one, or the method of an object that
  nothing else keeps, use `connect(receiver, weak=False)`.

To use the services before or after a view, write a middleware instead.

`app.events` is also a namespace, for the signals of your application:

```python
ordered = shop.events.signal("ordered")


@ordered.connect
def thank(application, *, book):
    print(f"Thank you for {book}")


ordered.send(shop, book="Dune")
```

### Writing a node

A node has a single method to write: `resolve` receives the environ and returns
a WSGI application, which can be a `Response`. The errors are handled. This one
chooses an application by the host:

```python
from kettu.exceptions import HTTPError
from wolf.app.nodes import Node
from wolf.app.request import Request


class ByHost(Node):

    def __init__(self, applications):
        self.applications = applications

    def resolve(self, environ):
        application = self.applications.get(Request(environ).domain)
        if application is None:
            raise HTTPError(404)
        return application


client = TestApp(ByHost({"blog.example.com": blog, "example.com": shop}))
client.get("/about", headers={"Host": "blog.example.com"})
client.get("/about", headers={"Host": "example.com"}, status=404)
client.get("/about", headers={"Host": "example.org"}, status=404)
```

## API

### `wolf.app.Application`

- `Application(*, resolver, middlewares=(), services=..., sinks=..., events=..., request_cls=Request)`
- `use(*components)`: install some [components](services.md#components).
- `endpoint`: the resolver, wrapped in the middlewares. It is made once.
- `resolve(environ)`: the response of a request, or the sink that will answer.
- `handle_exception(exc_info, environ)`: log an unexpected error, send
  `on_error`, and return a 500.

An application is only equal to itself, and can be the key of a dict.

### `wolf.app.nodes`

- `Node`: the abstract class. Write `resolve(environ)`, and override
  `handle_exception(exc_info, environ)` if needed.
- `Mapping(applications)`: a dict of WSGI applications, by path.
- `Mapping.find(environ)`: the application of a path, or `None`. The environ is
  adapted to it.
- `error_response(status, body=None, headers=None)`: the response of an error,
  in plain text by default. In a view, raise a `HTTPError` instead.
- `ERROR_HEADERS`: a key of the environ. Its value is a list of pairs: the
  headers to add to the errors that become a response. `CORS` uses it.

### `wolf.app.events`

- `Events`: a `blinker.Namespace`. `Application` makes its own.
- `Events.lifecycle`: the four signals above, in a `Lifecycle`.

# Nodes

A node is a WSGI application that finds another one, and lets it answer. An
`Application` finds a view, and a `Mapping` finds an application. They can be
nested, and mixed with the applications of other frameworks.

```python
from kettu.exceptions import HTTPError
from kettu.response import ResponseHeaders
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
| `errors`      | an empty `ErrorHandlers` | your answers to [the errors](#the-errors) |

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
| any other one                      | a 500 |

The first three are expected: they are only logged as `debug`, by
`Application`. The last one is logged as `critical`, with its traceback, and
the client is not told about it.

These answers are in plain text, made by `Response.error`. To give another
format to all of them, [override it](response.md#the-format-of-the-errors).

An application also has its own answers, by type of error or by status:

```python
class OutOfStock(Exception):
    pass


@shop.errors.register(OutOfStock)
def out_of_stock(request, error):
    return Response.error(409, f"There is no {error} left.")


@shop.resolver.router.register("/buy")
def buy(request):
    raise OutOfStock("tea")


@shop.errors.register(404)
def not_found(request, error):
    return Response.html("<h1>Nothing here</h1>", status=404)


assert client.get("/shop/buy", status=409).text == "There is no tea left."
assert client.get("/shop/bye", status=404).text == "<h1>Nothing here</h1>"
```

- **The handler of the closest type is used**: one for `LookupError` also
  answers to a `KeyError`, unless this one has its own. Those of wolf come after
  all of yours: one for `ValueError` also answers to a `ParsingException`, which
  is a `ValueError`.
- **A status is for all the errors that lead to it**: 400 has the
  `HTTPError(400)` and the `ParsingException`, 413 has the `ContentTooLarge`.
  The error is then not always a `HTTPError`, with its `body` and its `headers`.
- A status comes before `HTTPError`, which is for all the statuses without a
  handler: a 405, a 415... A type that is more precise, like `ParsingException`
  or your own subclass of `HTTPError`, comes before the status.
- **It is called once the services are closed**: the SQL session is already
  rolled back, and `request.get` can't be used. It is also given the error of a
  SQL commit that was refused. To keep the work of the view, catch the error
  there.
- An error that has a handler is expected: it is logged as `debug`, and
  `on_error` is not sent. But a service that fails while it is closed is always
  logged as `critical`.
- **If a handler fails, the answer is the 500 of wolf, in plain text.** No other handler
  is tried. Its error is logged as `critical`, and `on_error` is sent. There is
  always an answer, but not always a nice page.
- The headers of a `HTTPError` are yours to keep: `Allow` for a 405,
  `WWW-Authenticate` for a 401. They are in `error.headers`.
- `app.errors` is a `TypedValue` of signature_registries: `common | mine` has
  the handlers of both, and `mine` comes first.
- They are those of a single application: neither its sinks nor the `Mapping`
  around it use them.

#### A page with the layout

A page needs services, like the `UI`. The handler opens its own, as
[a stream](services.md#streaming-a-response) does:

```python
from wolf.rendering import html, renderer
from wolf.rendering.ui import UI


ui = UI()
blog.use(ui)


@ui.layouts.register(..., name="")
def layout(request, view, context, name, content):
    return f"<html><body>{content}</body></html>"


@html
@renderer
def error_page(request, error):
    return f"<h1>{error.status.phrase}</h1>"


@blog.errors.register(HTTPError)
def http_error(request, error):
    with request.bind(blog.services):
        response = error_page(request, error)
    response.status = error.status
    for name, value in ResponseHeaders(error.headers or ()).items():
        response.headers.setdefault(name, value)
    return response


answer = client.get("/unknown", status=404)
assert answer.text == "<html><body><h1>Not Found</h1></body></html>"
```

**The middlewares are not called again**: there is no HTTP session, hence no
user and no flash messages. If the layout shows them, let the middleware wrap
the page. With the `HTTPSession` that was given to the application:

```py
    with request.bind(blog.services):
        response = http_session(error_page)(request, error)
```

What the view had changed in the HTTP session is not there: it was not saved.

#### The unexpected errors

A handler of `Exception`, or of 500, replaces the 500. If there are both, that of
500 is used. It changes nothing else: the error is still logged as `critical`,
`on_error` is sent, and a 404 keeps its answer.

**It should depend on nothing**: neither the services, the layout nor a
template. What is broken is unknown, and it can be one of them. A fixed page is
the safest:

```python
SORRY = "<h1>Something went wrong. We were told.</h1>"

broken = Application(resolver=RouteResolver())


@broken.errors.register(Exception)
def unexpected(request, error):
    return Response.html(SORRY, status=500)


@broken.resolver.router.register("/")
def index(request):
    raise RuntimeError("Something the client must not know.")


assert TestApp(broken).get("/", status=500).text == SORRY
```

`handle_exception` is what logs the unexpected errors, and sends `on_error`.
Override it to do it differently, or to return `None`: the error is then raised
again, whatever the handlers, for the node or the server that called this one.
This is useful in a debugger, or for a server that shows the errors:

```python
import pytest


class Debugged(Application):

    def handle_exception(self, exc_info, environ):
        super().handle_exception(exc_info, environ)
        return None


debugged = Debugged(resolver=broken.resolver, errors=broken.errors)
with pytest.raises(RuntimeError):
    TestApp(debugged).get("/")
```

The other nodes have no handlers: a `Mapping` always answers in plain text, and
its `handle_exception` returns the 500.

### The events

An application announces four things, with the signals of
[blinker](https://blinker.readthedocs.io/). It is the sender of each of them:

| `app.events.lifecycle` | When | Argument |
|------------------------|------|----------|
| `on_init`     | before the first request. **You send it**, when you start the server | |
| `on_request`  | a request was created. Its services are not available yet | `request` |
| `on_response` | the view and the middlewares gave a response. The services are still open | `response` |
| `on_error`    | an unexpected error became a 500, or a handler failed. The services are closed | `exc_info` |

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
- A `HTTPError` is an answer, and so is an error that has a handler:
  `on_error` is not sent.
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

- `Application(*, resolver, middlewares=(), services=..., sinks=..., events=..., request_cls=Request, errors=...)`
- `use(*components)`: install some [components](services.md#components).
- `endpoint`: the resolver, wrapped in the middlewares. It is made once.
- `resolve(environ)`: the response of a request, or the sink that will answer.
- `errors`: the `ErrorHandlers` of the application.
- `handle_exception(exc_info, environ)`: log an unexpected error, send
  `on_error`, and return a 500. A handler of `Exception`, or of 500,
  replaces this 500, but not a `None`.

An application is only equal to itself, and can be the key of a dict.

### `wolf.app.nodes`

- `Node`: the abstract class. Write `resolve(environ)`, and override
  `handle_exception(exc_info, environ)` if needed.
- `Mapping(applications)`: a dict of WSGI applications, by path.
- `Mapping.find(environ)`: the application of a path, or `None`. The environ is
  adapted to it.
- `ERROR_HEADERS`: a key of the environ. Its value is a list of pairs: the
  headers to add to the errors that become a response. `CORS` uses it.

### `wolf.app.errors`

- `ErrorHandlers`: a dict of handlers, by type of error or by status. A handler
  receives the request and the error, and returns a `Response`, or any WSGI
  application.
- `ErrorHandlers.register(error)`: a decorator. It takes a type or a status.
- `ErrorHandlers.find(error)`: the handler of an expected error, or `None`.
- `ErrorHandlers.unexpected`: the handler of 500 or of `Exception`, or `None`.
- `DEFAULTS`: the handlers of any node. Those of an application come first.

### `wolf.app.events`

- `Events`: a `blinker.Namespace`. `Application` makes its own.
- `Events.lifecycle`: the four signals above, in a `Lifecycle`.

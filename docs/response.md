# Response

A view answers with a `Response`, or refuses by raising a `HTTPError`.

```python
from kettu.exceptions import HTTPError
from webtest import TestApp
from wolf.app import Application
from wolf.app.response import Response
from wolf.resolvers.routing import RouteResolver


app = Application(resolver=RouteResolver())
client = TestApp(app)
route = app.resolver.router.register

books = {"1": "Dune"}


@route("/books/{uid}")
def book(request):
    title = books.get(request.route.params["uid"])
    if title is None:
        raise HTTPError(404, "No such book.")
    return Response.json({"title": title})


assert client.get("/books/1").json == {"title": "Dune"}
assert client.get("/books/2", status=404).text == "No such book."
```

## Concepts

### Answering or refusing

This is the most important choice of a view, because it decides what is saved:

|                              | `return Response(400)` | `raise HTTPError(400)` |
|------------------------------|------------------------|------------------------|
| What the client receives     | a 400                  | a 400                  |
| The HTTP session             | saved                  | not saved              |
| The SQL session of `wolf_sql`| committed              | not committed          |
| The mails of `PostOffice`    | sent                   | not sent               |

A form shown again with its errors is an answer: the flash messages it used
must be saved. A missing object or a forbidden action is a refusal. A
`HTTPError` can be raised at any depth, by a function that knows nothing about
the response.

An unexpected error is a refusal too: the client receives a 500, which tells
nothing about the error. See [the errors](nodes.md#the-errors).

### Which class to use

In the views of an application, use `Response`. In a package that several
applications share, use `request.response_cls`: the application may have its
own class.

```python
from wolf.app.request import Request


class SafeResponse(Response):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.headers.setdefault("X-Content-Type-Options", "nosniff")


class SafeRequest(Request):
    response_cls = SafeResponse


safe = Application(resolver=RouteResolver(), request_cls=SafeRequest)


@safe.resolver.router.register("/")
def index(request):
    return request.response_cls.html("<p>Hello</p>")


assert TestApp(safe).get("/").headers["X-Content-Type-Options"] == "nosniff"
```

To add a header to all the responses, whatever their class, write a
[middleware](middlewares.md).

### The format of the errors

`Response.error` makes the answers to the errors, in plain text. An application
uses the one of its own class: override it, and all its errors change, from the
404 of the resolver to the unexpected 500. For an API in JSON:

```python
class ApiResponse(Response):

    @classmethod
    def error(cls, status, body=None, *, headers=None):
        if isinstance(body, bytes):  # That of a HTTPError.
            body = body.decode()
        return cls.json({"error": body}, status=status, headers=headers)


class ApiRequest(Request):
    response_cls = ApiResponse


api_app = Application(resolver=RouteResolver(), request_cls=ApiRequest)
answer = TestApp(api_app).get("/unknown", status=404)
assert answer.json == {"error": "Nothing matches the given URI"}
```

- It also answers when something is broken: it should depend on nothing, neither
  the services nor a template. For a page, or for a single type of error,
  register [a handler](nodes.md#the-errors).
- A `Mapping`, `TrustedHosts` and the static files are not part of the
  application: they keep the plain text.

### The headers and the cookies

`response.headers` is a mapping whose names are case-insensitive. The most
common ones are also attributes, which convert their value:

```python
from datetime import datetime, timezone


@route("/report")
def report(request):
    response = Response.html("<p>Report</p>")
    response.headers.cache_control = "private, max-age=60"
    response.headers.last_modified = datetime(2026, 12, 25, tzinfo=timezone.utc)
    response.headers.add("Vary", "Accept")
    response.cookies.set("theme", "dark", httponly=True)
    return response


answer = client.get("/report")
assert answer.headers["Last-Modified"] == "Fri, 25 Dec 2026 00:00:00 GMT"
assert client.cookies["theme"] == "dark"
```

`headers.add` merges the values of a header that is a list, and
`headers[name] = value` replaces it. The headers given to a response are
copied: a constant can be shared.

The `Content-Length` is computed, unless the body is a stream.

### Streaming

The body can be an iterator of bytes. It is sent as it is produced, without a
`Content-Length`:

```python
@route("/export")
def export(request):
    def rows():
        for uid, title in books.items():
            yield f"{uid},{title}\n".encode()

    return Response(200, rows(), {"Content-Type": "text/csv"})


assert client.get("/export").text == "1,Dune\n"
```

It must be an *iterator*: a list raises a `TypeError`.

**The services of the view are closed before the stream is read.** What it
needs has to be read in the view, or the stream opens its own services: see
[streaming a response](services.md#streaming-a-response).

### Sending a file

`FileWrapperResponse` sends a file, given by its path. The server may do it by
itself, without going through Python:

```python
from pathlib import Path
from kettu.headers import ContentDisposition
from wolf.app.response import FileWrapperResponse


Path("invoice.txt").write_text("42 EUR")


@route("/invoice")
def invoice(request):
    response = FileWrapperResponse(Path("invoice.txt"), headers={
        "Content-Type": "text/plain",
    })
    response.headers.content_disposition = ContentDisposition(
        "attachment", "facture n°42.txt")
    return response


answer = client.get("/invoice")
assert answer.text == "42 EUR"
assert answer.headers["Content-Length"] == "6"
```

`ContentDisposition` gives the name under which the browser saves the file. It
accepts any name, even one given by a user.

A client can ask for a part of the file, with the `Range` header: this is how
a browser resumes a download, or moves in a video. It is answered when the
response is sent, there is nothing to do in the view:

```python
answer = client.get("/invoice", headers={"Range": "bytes=3-"}, status=206)
assert answer.text == "EUR"
assert answer.headers["Content-Range"] == "bytes 3-5/6"

answer = client.get("/invoice", headers={"Range": "bytes=6-"}, status=416)
assert answer.headers["Content-Range"] == "bytes */6"
```

- To resume a download, a browser needs to know that the file is still the
  same. Give an ETag that is not weak, or a `Last-Modified`: if they have
  changed, the whole file is sent.
- The `Accept-Ranges` header decides. A `Path` has `bytes`. With `none`, the
  file is always sent whole: do it if a finisher counts the downloads or
  deletes the file, as a client can ask for several parts.
- A `BytesIO` is always sent whole, as its content is often made for each
  request. If it is always the same, give it `Accept-Ranges: bytes`.
- Several parts that don't touch give the whole file.

The Content-Type is not guessed. For the static files of a site, use
[`ResourceManager`](services.md#static-files-resourcemanager).

### After the response

`add_finisher` registers something to call once the response was sent. It
receives the response:

```python
sent = []


@route("/slow")
def slow(request):
    response = Response.html("Accepted", status=202)
    response.add_finisher(lambda response: sent.append(response.status))
    return response


client.get("/slow")
assert sent == [202]
```

The finishers are called in the order in which they were added. The client has
its answer, but the worker of the server is still busy, and the services are
closed. An error there can't change the response anymore. For a long or an
important task, use a queue.

## API

### `wolf.app.response.Response`

- `Response(status=200, body=None, headers=None)`: the body is a `str`, encoded
  in UTF-8, some `bytes`, an iterator of `bytes`, or `None`. The headers are a
  mapping or an iterable of pairs. **There is no default Content-Type**: the
  constructors below set it.

- `Response.html(body, *, status=200, headers=None)`: HTML in UTF-8. Nothing is
  escaped: use `html.escape` for what comes from a user, or a
  [template](rendering.md), which does it.

- `Response.json(data, *, status=200, headers=None)`: the data, serialized by
  `orjson`. It accepts dates and UUIDs.

- `Response.redirect(location, *, status=303, headers=None)`: the default is a
  `303 See Other`: the browser follows it with a GET, even after a POST. A
  status that is not a redirection raises a `ValueError`.

- `Response.error(status, body=None, *, headers=None)`: the description of an
  error, in plain text unless the headers have another Content-Type. Without a
  body, this is the description of the status. It is an answer: in a view,
  [raise a `HTTPError`](#answering-or-refusing) to refuse.

- `Response.from_httperror(error)`: `Response.error`, with the status, the body
  and the headers of a `HTTPError`.

| Attribute  | |
|------------|---|
| `status`   | a `http.HTTPStatus` |
| `body`     | as it was given |
| `headers`  | a `ResponseHeaders` of kettu |
| `cookies`  | the same as `headers.cookies`. `cookies.set(name, value, **options)` adds one |

- `add_finisher(task)`: call `task(response)` once the response was sent.

- `get_content()`: the whole body in bytes, or `None` for a stream.

- `close()`: close the body, then call the finishers. The server does it.

A response is a WSGI application: it is called with `environ` and
`start_response`. For a HEAD, it sends its headers without its body.

### `wolf.app.response.FileWrapperResponse`

- `FileWrapperResponse(body, status=200, headers=None, *, block_size=65536)`:
  the body is a `pathlib.Path` or a `BytesIO`. The file is opened when the
  response is sent.

- `select_part(headers, method)`: become a 206 or a 416, if the
  [headers of the request](request.md) ask for a part of the file. It is called
  when the response is sent.

- `part`: the offset and the length of what is sent, or `None` for the whole
  file.

### `kettu.exceptions.HTTPError`

- `HTTPError(status, body=None, headers=None)`: without a body, the description
  of the status is sent. The body is a plain text, unless the headers have
  another Content-Type.

```python
@route("/api")
def api(request):
    raise HTTPError(
        401, '{"error": "token"}',
        {"Content-Type": "application/json", "WWW-Authenticate": "Bearer"})


assert client.get("/api", status=401).json == {"error": "token"}
```

### `wolf.abc.response.ResponseProtocol`

The contract of a response, for the middlewares and the reusable packages.

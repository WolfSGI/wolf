# Services

A service is an object that a view needs and doesn't create: a SQL session, the
current user, a mailbox. It is registered once in the application, and
`request.get` gives it, by its class.

wolf uses [svcs](https://svcs.hynek.me/) for this: `application.services` is a
`svcs.Registry`, and each request has its own container.

```python
from webtest import TestApp
from wolf.app import Application
from wolf.app.response import Response
from wolf.resolvers.routing import RouteResolver


app = Application(resolver=RouteResolver())
client = TestApp(app)
route = app.resolver.router.register


class Settings(dict):
    pass


class Cart:

    def __init__(self, currency):
        self.currency = currency


def get_cart(svcs_container):
    return Cart(svcs_container.get(Settings)["currency"])


app.services.register_value(Settings, Settings(currency="EUR"))
app.services.register_factory(Cart, get_cart)


@route("/cart")
def show_cart(request):
    return Response.json(request.get(Cart).currency)


assert client.get("/cart").json == "EUR"
```

## Concepts

### Values and factories

- A **value** is shared by all the requests, and by all the threads: the
  settings, a client of an API, a pool of connections.
- A **factory** makes an object for each request that asks for it. It is called
  at the first `request.get`, and the same object is then returned until the
  end of the request. What is not asked for costs nothing.

A factory receives the container if its first argument is named
`svcs_container`. It can then ask for other services, `Request` included.

A class is only a key. To have two services of the same class, create a class
for each of them, or a `typing.NewType`.

### Services that have to be closed

A factory can be a context manager. What precedes the `yield` prepares the
service. What follows is run at the end of the request, once the view and the
middlewares have answered, but **before the response is sent**:

```python
from contextlib import contextmanager


class Connection:
    is_open = True


connections = []


@contextmanager
def connect():
    connection = Connection()
    connections.append(connection)
    try:
        yield connection
    finally:
        connection.is_open = False


app.services.register_factory(Connection, connect)


@route("/connected")
def connected(request):
    return Response.json(request.get(Connection).is_open)


assert client.get("/connected").json is True
assert connections[0].is_open is False
```

There is still time to answer with an error: if a service fails while it is
closed, the client receives a 500, and not the 200 of the view. An error raised
there means "the request failed". If it doesn't matter, the service has to
catch it.

### The closing phases

Some services do their work when they are closed: this is where a SQL session is
committed, or a mail sent. The order is then important. A mail that confirms an
order must not be sent if the order can't be saved.

This order can't be the one in which a view asked for the services. So each
factory declares its phase, with `@closing`:

| Phase                | For                                          | Examples |
|----------------------|----------------------------------------------|----------|
| `Phase.DEFAULT`      | the services that declare nothing. What can fail is done here, while everything can still be cancelled | storing a file |
| `Phase.COMMIT`       | making the data of the request permanent     | the SQL session of `wolf_sql` |
| `Phase.AFTER_COMMIT` | what can't be undone, or only makes sense once the data is permanent | a mail, a job in a queue, a cache to clear |
| `Phase.RELEASE`      | what protects or serves the other phases     | a lock, a temporary folder |

Within a phase, the last one that was created is closed first: a service can
use those it asked for when it was created.

```python
from kettu.exceptions import HTTPError
from wolf.app.container import Phase, closing


class Orders(list):
    pass


class Notifications(list):
    pass


journal = []


@closing(Phase.COMMIT)
@contextmanager
def save_orders():
    orders = Orders()
    yield orders
    # Not reached if the request has failed.
    journal.append(f"{len(orders)} saved")


@closing(Phase.AFTER_COMMIT)
@contextmanager
def send_notifications():
    notifications = Notifications()
    yield notifications
    journal.append(f"{len(notifications)} sent")


app.services.register_factory(Orders, save_orders)
app.services.register_factory(Notifications, send_notifications)


@route("/order/{quantity:digit}", methods=["POST"])
def order(request):
    # The order of these two lines doesn't matter.
    request.get(Orders).append("a book")
    request.get(Notifications).append("Thank you!")
    if request.route.params["quantity"] == "0":
        raise HTTPError(400, "Nothing to order.")
    return Response.redirect(request.application_uri)


client.post("/order/1", status=303)
assert journal == ["1 saved", "1 sent"]

journal.clear()
client.post("/order/0", status=400)
assert journal == []
```

### When the request has failed

A request fails when the view, a middleware or a service raises an error, a
`HTTPError` included. A returned response is an answer, whatever its status:
see [answering or refusing](response.md#answering-or-refusing).

The error is raised at the `yield` of the services, so that they can give up:

- **always**, for those of `COMMIT` and `AFTER_COMMIT`;
- **only if they ask for it** for the others, with
  `suppress_context_exit=False`. By default, svcs hides the error from them.

This flag is needed by a service of another phase that saves something. Without
it, the service would believe that everything went well, and keep the work of a
request that failed:

```python
class Uploads(list):
    pass


@contextmanager
def store_uploads():
    uploads = Uploads()
    yield uploads
    journal.append(f"{len(uploads)} stored")


app.services.register_factory(
    Uploads, store_uploads, suppress_context_exit=False)


@route("/upload", methods=["POST"])
def upload(request):
    request.get(Uploads).append("a file")
    raise HTTPError(400)


client.post("/upload", status=400)
assert journal == []
```

When a service fails while it is closed, those that remain are told in the same
way: a SQL commit that fails prevents the mails from being sent.

### What the phases can't do

The phases are only about the services. **What a middleware saves is saved
before all of them**: the HTTP session, and the transaction of the
`transaction` module with the ZODB. If a middleware fails, the SQL session is
not committed. The opposite is not true: a flash message can remain in the HTTP
session after a SQL commit that failed.

What a phase did can't be cancelled by the next ones either. If a mail can't be
sent, the client receives a 500 although the data is saved. When it matters,
save the message with the data, and send it later from a queue.

While it is closed, a service can only use those that are still open: the ones
of a later phase, and the ones of its own phase created before it. Nothing
checks it.

### Streaming a response

A stream is read when the response is sent, so once the services are closed. It
can have its own services, by binding the request again:

```python
@route("/stream")
def stream(request):
    registry = request.services.registry

    def rows():
        with request.bind(registry):
            connection = request.get(Connection)
            for number in range(3):
                assert connection.is_open
                yield f"{number}\n".encode()

    return Response(200, rows(), {"Content-Type": "text/plain"})


assert client.get("/stream").text == "0\n1\n2\n"
assert not any(connection.is_open for connection in connections)
```

They are closed at the end of the stream, even if the client leaves before. But
the client has already received the "200 OK": an error can only interrupt the
response. What a middleware gave to the request, such as the HTTP session, is
not there: read it in the view.

### Services on demand

With `@ondemand`, a view receives its services by their annotations, instead of
asking for them:

```python
from wolf.app.decorators import ondemand


class Discount:
    """No service is registered for this one."""


@route("/total")
@ondemand
def total(cart: Cart, settings: Settings, discount: Discount | None = None):
    return Response.json([cart.currency, dict(settings), discount])


assert client.get("/total").json == ["EUR", {"currency": "EUR"}, None]
```

Each parameter is, in this order:

1. the named argument that was given, such as the `context` of a view;
2. the service of its annotation. `User | None` stands for `User`;
3. its default value.

Without a default, a missing service is an error, even if the annotation accepts
`None`. The positional arguments are ignored: ask for the request with
`request: Request`. `@ondemand` is the closest decorator to the function, under
`@html` or `@json`.

It also works on a method, a class, and the elements of a page.

## Components

A component is something to install in an application. It registers its
services, connects itself to the events, or answers under a path:

```python
from wolf.app.pluggability import Installable


class Clock:

    def __init__(self, timezone):
        self.timezone = timezone


class ClockService(Installable):

    def __init__(self, timezone="UTC"):
        self.timezone = timezone

    def install(self, application):
        application.services.register_factory(Clock, self.get_clock)

    def get_clock(self):
        return Clock(self.timezone)


app.use(ClockService("Europe/Paris"))


@route("/clock")
def clock(request):
    return Response.json(request.get(Clock).timezone)


assert client.get("/clock").json == "Europe/Paris"
```

`app.use` accepts several components, and calls their `install`, in order. This
is all that a reusable package needs.

### Several kinds of targets

`install_method` is for a component that can be installed on several kinds of
objects, each one in its own way. Don't override `install` then: it calls the
methods whose `_for` accepts the target.

This one counts the requests of an application, or of all those of a
`Mapping`:

```python
from wolf.app.nodes import Mapping
from wolf.app.pluggability import install_method


class Counter(Installable):

    def __init__(self):
        self.requests = 0

    def count(self, application, request):
        self.requests += 1

    @install_method(_for=Application)
    def on_application(self, application):
        # The signals don't keep their receivers alive by default.
        application.events.lifecycle.on_request.connect(
            self.count, weak=False)

    @install_method(_for=Mapping)
    def on_mapping(self, mapping):
        for node in mapping.values():
            if isinstance(node, Application):
                self.on_application(node)


one, all_of_them = Counter(), Counter()
app.use(one)
all_of_them.install(Mapping({
    "/shop": app, "/blog": Application(resolver=RouteResolver())}))

client.get("/clock")
assert one.requests == all_of_them.requests == 1
```

`_for` is a class or a tuple of classes, and accepts their subclasses. All the
methods that accept the target are called, in the order of their names. If there
is none, a warning is logged. The documentation of
[`wolf.app.pluggability`](../src/wolf/app/pluggability.py) has a longer
example, which tells a load balancer whether a site works.

## The components of wolf

### Mails: `PostOffice`

`PostOffice(path)` gives a `Mailman`. What is posted is written in a `Maildir`
in `Phase.AFTER_COMMIT`, unless the request has failed. Another program sends
the mails, such as [postrider](https://pypi.org/project/postrider/).

```python
from pathlib import Path
from wolf.app.services.post import Mailman, PostOffice


app.use(PostOffice(Path("mails")))
Path("invoice.txt").write_text("42 EUR")


@route("/contact", methods=["POST"])
def contact(request):
    request.get(Mailman).post(
        "shop@example.com",
        ["ana@example.com"],
        "Your invoice",
        "Here it is.",
        html="<p>Here it is.</p>",
        files={"invoice.txt": Path("invoice.txt")},
    )
    return Response.redirect(request.application_uri)


client.post("/contact", status=303)
assert len(list(Path("mails/new").iterdir())) == 1
```

- `Mailman.post(origin, targets, subject, text, html=None, files=None)`: `files`
  is a dict: a name, then a path or a binary file. The files are read
  immediately.
- `Mailman.create_message(...)`: the same arguments. It returns the message
  without posting it.

### Flash messages: `Flash`

`Flash(key="flashmessages")` gives a `SessionMessages`: some messages to show on
the next page. They are kept in the HTTP session, under this key, so
[`HTTPSession`](middlewares.md#httpsession) is needed.

```py
from wolf.app.services.flash import Flash, SessionMessages


app.use(Flash())


def save(request):
    request.get(SessionMessages).add("Saved.", type="success")
    return Response.redirect(request.application_uri)


def show(request):
    for message in request.get(SessionMessages):
        ...  # message.body and message.type
```

- `add(body, type="info")` adds a message.
- Iterating gives each `Message(body, type)` and removes it: a message is shown
  once.

### Users: `SessionAuthenticator`

It gives two services:

- `authsources.identity.User`: the current user, or `None`. This is what the
  [access control](middlewares.md#noanonymous-and-protected) reads. If no
  authenticator is installed, `request.get(User, default=None)` is also `None`;
- `authsources.authenticator.Authenticator`: to log in and out.

The users come from *sources*, of the
[authsources](https://pypi.org/project/authsources/) package: a dict, a
database, a LDAP directory... The id of the user is kept in the HTTP session,
with the name of the source.

A whole example, with a login page, is in
[the middlewares](middlewares.md#a-login-page).

- `SessionAuthenticator(*, user_key, sources=None)`: `user_key` is the name used
  in the HTTP session, and `sources` a dict of sources by name.
- `challenge(request, credentials)`: ask each source that can do it whether it
  knows these credentials. Returns the name of the source and the user, or
  `(None, None)`. This doesn't log in.
- `remember(request, source_id, user)`: log in. The user is known immediately,
  and the id of the HTTP session changes.
- `forget(request)`: log out. The HTTP session is emptied, and its id changes.
- `identify(request)`: the current user. `request.get(User)` calls it once.

What a source can do depends on its actions:

| Protocol of `authsources` | Used by     | |
|---------------------------|-------------|---|
| `Preflight`               | `identify`  | recognizes a user from the request alone, like a token |
| `Getter`                  | `identify`  | finds a user by id |
| `Challenge`               | `challenge` | checks some credentials |

For `Getter` and `Challenge`, the source is bound to the request: an action
finds it in `self.source.bindings["request"]`, and can use its services.

To remember the user elsewhere than in the HTTP session, inherit from
`BaseAuthenticator` and write `get_stored_info`, `remember` and `forget`.

### Static files: `ResourceManager`

It serves the files of a `Repository` of
[html_resources](https://pypi.org/project/html_resources/), under a path:

```python
from html_resources.library import Library
from html_resources.store import Repository
from wolf.app.services.resources import ResourceManager


static = Path("static").resolve()
static.mkdir()
(static / "style.css").write_text("p { color: teal }")

repository = Repository()
repository.add(Library.from_discovery("shop", static))
app.use(ResourceManager(repository, "/static"))

answer = client.get("/static/shop/style.css")
assert answer.content_type == "text/css"
etag = {"If-None-Match": answer.headers["ETag"]}
client.get("/static/shop/style.css", headers=etag, status=304)

part = {"Range": "bytes=0-0"}
assert client.get("/static/shop/style.css", headers=part, status=206).text == "p"
```

It answers before the middlewares: **these files are public**, even with
`NoAnonymous`. All those of the repository can be downloaded: choose them with
the `restrict` argument of `from_discovery`.

- `ResourceManager(repository, path, *, cache_control="no-cache")`: by default,
  the browser keeps the files but asks each time if they have changed: it then
  receives a 304, without the file. With `cache_control="max-age=3600"`, it
  doesn't ask for an hour, and can show an old version. `If-Match` and
  `If-Unmodified-Since` can give a 412. The ETags are weak: `If-Match` only
  accepts `*`, and a download is resumed with the date.

It also gives a `BoundResources`, with which a view adds its styles and its
scripts to the page: see [the resources of a page](rendering.md#the-resources-of-a-page).

### Translations: `TranslationService`

It chooses a language from the `Accept-Language` header, and gives:

- `Locale`: the language of the visitor, a string;
- `Translator`: its `translate` method, used by the templates too;
- `Translations`: all the catalogs.

```python
from vernacular import Translations
from wolf.app.services.translation import Locale, TranslationService


app.use(TranslationService(
    translations=Translations(), accepted_languages=["fr", "en"]))


@route("/language")
def language(request):
    return Response.json(request.get(Locale))


def get_language(accepted):
    return client.get("/language", headers={"Accept-Language": accepted}).json


assert get_language("en, fr;q=0.5") == "en"
# None of them: the first one of the application.
assert get_language("de") == "fr"
```

- `TranslationService(*, translations, accepted_languages, default_domain="default")`:
  the languages of the application, the default one first.
- `TranslationService.from_paths(*, paths, accepted_languages, default_domain="default")`:
  the same, with the catalogs of some folders, in the layout of gettext:
  `{path}/{language}/LC_MESSAGES/{domain}.po`. The `.mo` files are used. Set
  `vernacular.COMPILE = True` before to make them.

To choose the language differently, from the profile of the user for example,
register your own factory for `Locale` after the component.

### Elsewhere

| Package | Gives |
|---------|-------|
| [`wolf.rendering.ui.UI`](rendering.md#ui) | the templates, the layouts and the slots |
| [wolf_sql](https://github.com/WolfSGI/wolf_sql) | a SQL session, with SQLModel, committed in `Phase.COMMIT` |
| [wolf_form](https://github.com/WolfSGI/wolf_form) | forms, with deform, and their CSRF token |
| [wolf_jwt](https://github.com/WolfSGI/wolf_jwt) | signed tokens |

## API

### `application.services`

A `svcs.Registry`. The two methods you need:

- `register_value(cls, value)`: the same object for all the requests.
- `register_factory(cls, factory, *, suppress_context_exit=True, ping=None)`: an
  object for each request. `ping` is a function that checks that the service
  works.

Registering a class again replaces its service.

wolf registers these ones:

| Class            | |
|------------------|---|
| `Application`    | the application |
| `URIResolver`    | its resolver |
| `Request`        | the request |
| `Query`, `Cookies`, `Data` | those of the request. Useful with `@ondemand` |
| `MatchedRoute`   | the route that was found. Missing until then |
| `Params`, `Extra`| the variables of the path, and the values for the requirements: see [the resolvers](resolvers.md#params-and-extra) |

### `RequestContainer`

`request.services`: the container of a request, a `svcs.Container`.

- `register_local_value(cls, value)`: give a service to this request only. This
  is what a middleware uses.
- `register_local_factory(cls, factory)`: the same, with a factory. The service
  is replaced even if it was already given.
- `registry`: the registry of the application.

### `wolf.app.container`

- `closing(phase)`: declare the phase of a factory. It is the first decorator,
  above `@contextmanager`.
- `Phase`: `DEFAULT`, `COMMIT`, `AFTER_COMMIT` and `RELEASE`.

### `wolf.app.decorators`

- `ondemand(func)`: call a function with the services it asks for.

### `wolf.app.pluggability`

- `Installable`: the parent of the components. Override `install(application)`.
- `install_method(_for=...)`: a method that installs the component on a kind of
  target.

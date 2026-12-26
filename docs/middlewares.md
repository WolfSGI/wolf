# Middlewares

A middleware is run around the views. There are two kinds:

- those of the **application** receive a `Request`, with its services, and a
  `Response`. This is the usual kind;
- those of **WSGI** wrap a whole application, whatever it is made with. They
  come before everything else.

## Concepts

### Writing a middleware

It is a function that receives the next step, and returns the one that replaces
it:

```python
from time import perf_counter
from webtest import TestApp
from wolf.app import Application
from wolf.app.response import Response
from wolf.resolvers.routing import RouteResolver


def timer(handler):
    def timed(request, *args, **kwargs):
        start = perf_counter()
        response = handler(request, *args, **kwargs)
        duration = (perf_counter() - start) * 1000
        response.headers["Server-Timing"] = f"view;dur={duration:.1f}"
        return response
    return timed


app = Application(resolver=RouteResolver(), middlewares=(timer,))


@app.resolver.router.register("/")
def index(request):
    return Response.html("<p>Hello</p>")


assert TestApp(app).get("/").headers["Server-Timing"].startswith("view;dur=")
```

It can also answer by itself, without calling the next step, or raise a
`HTTPError`. With some options, it is a class whose `__call__` receives the next
step, as those of wolf are.

`timer` is called once, when the first request arrives, and `timed` for each
request. `functools.wraps` is not needed.

### The order

The first one of the list is called first, and receives the response last:

```
middlewares=(CORS(...), HTTPSession(...), NoAnonymous(...))

request  → CORS → HTTPSession → NoAnonymous → resolver → view
response ← CORS ← HTTPSession ← NoAnonymous ←──────────────┘
```

- `CORS` comes first, for its headers to be on the answers of the others.
- `HTTPSession` comes before all those that need the HTTP session or the user:
  `NoAnonymous`, `Protected`, or yours.

Between two middlewares that save something, the last one of the list saves
first.

### For some views only

The `pipeline` of a view is a list of middlewares too. They are called after
those of the application, once the view was found: `request.route` is known, and
the view may have a context. Always pass the named arguments on.

This one checks a permission. The rules belong to your application: wolf only
knows whether there is a user.

```python
from authsources.identity import User
from kettu.exceptions import HTTPError


def requires(rule):
    def middleware(handler):
        def checker(request, **kwargs):
            user = request.get(User, default=None)
            if user is None:
                raise HTTPError(401)
            if not rule(user, kwargs.get("context")):
                raise HTTPError(403)
            return handler(request, **kwargs)
        return checker
    return middleware


def is_admin(user, context):
    return user.id == "admin"


@app.resolver.router.register("/admin", pipeline=(requires(is_admin),))
def admin(request):
    return Response.html("<p>Secret</p>")


# There are no users in this application.
TestApp(app).get("/admin", status=401)
```

[`permissions.py`](https://github.com/WolfSGI/WolfExamples/blob/main/permissions.py),
in WolfExamples, has a complete version. Its rules also hide the links that the
user can't follow.

### What a middleware can do

The services are open while a middleware is running:

- `request.get(Something)` gives a service, before and after the view;
- `request.services.register_local_value(cls, value)` gives a service to the
  rest of the request.

What it saves is saved **before the services are closed**, so before the SQL
session is committed: see
[what the phases can't do](services.md#what-the-phases-cant-do).

Some answers never go through the middlewares of the application: those of the
[sinks](nodes.md#the-sinks), such as the static files, and the responses made
from an error. To change *all* the responses, write a WSGI middleware:

```python
def no_sniff(app):
    def wrapped(environ, start_response):
        def start(status, headers, exc_info=None):
            headers = [*headers, ("X-Content-Type-Options", "nosniff")]
            return start_response(status, headers, exc_info)
        return app(environ, start)
    return wrapped


answer = TestApp(no_sniff(app)).get("/unknown", status=404)
assert answer.headers["X-Content-Type-Options"] == "nosniff"
```

## `HTTPSession`

It gives a HTTP session to each request: some data about a visitor, kept
between the requests. It is a service, `http_session.Session`, and is used as a
dict.

The data is in a *store*, on the server. The browser only has a signed cookie,
with the id of the HTTP session. There are packages with a store for the
[files](https://pypi.org/project/http_session_file/), Redis, Memcached or
SQLite. A store in memory, for a test, is short:

```python
from copy import deepcopy
from http_session import Session, Store
from wolf.app.middlewares import HTTPSession


class MemoryStore(Store):
    TTL = 3600

    def __init__(self):
        self.data = {}

    def get(self, sid):
        return deepcopy(self.data.get(sid, {}))

    def set(self, sid, session):
        self.data[sid] = deepcopy(dict(session))

    def clear(self, sid):
        self.data[sid] = {}

    def delete(self, sid):
        self.data.pop(sid, None)


http_session = HTTPSession(
    store=MemoryStore(),
    secret="read it from the environment",
    salt="this one too",
    secure=False,  # Only for these examples, which are not in HTTPS.
)

shop = Application(resolver=RouteResolver(), middlewares=(http_session,))


@shop.resolver.router.register("/visits")
def visits(request):
    session = request.get(Session)
    session["visits"] = session.get("visits", 0) + 1
    return Response.json(session["visits"])


client = TestApp(shop)
assert [client.get("/visits").json for _ in range(3)] == [1, 2, 3]
assert TestApp(shop).get("/visits").json == 1
```

**Changing an object inside the HTTP session is not seen.** Say it with
`save()`:

```py
session["cart"].append(uid)
session.save()
```

### When it is saved

- A response saves it, whatever its status, if it was changed.
- An error doesn't, a `HTTPError` included.
- If it was only read, its lifetime is extended, in the store and in the
  cookie. If it was not used, nothing happens: a page that ignores the HTTP
  session doesn't keep a visitor logged in.

### Options

| Option          | Default  | |
|-----------------|----------|---|
| `store`         | required | a `http_session.Store` |
| `secret`        | required | signs the cookies. Keep it out of the code |
| `salt`          | random   | **set it in production.** Without it, the HTTP sessions are lost at each restart, and not shared between the processes. This is handy for tests, and logged as a warning |
| `TTL`           | the one of the store | the lifetime of the cookie, in seconds. One hour if the store has none |
| `cookie_name`   | `"sid"`  | |
| `secure`        | `True`   | the cookie is only sent in HTTPS |
| `httponly`      | `True`   | the scripts can't read the cookie |
| `samesite`      | `SameSite.lax` | of `http_session.cookie` |
| `domain`        | `None`   | only the host that gave the cookie receives it. A domain shares it with all its subdomains |
| `digest`        | `"sha1"` | the algorithm of the signature |
| `save_new_empty`| `False`  | save a new HTTP session even if nothing is in it |

## `NoAnonymous` and `Protected`

Both send the unknown users to a login page. They are opposites:

- `NoAnonymous`: **everything** needs a user, except what is listed;
- `Protected`: **only what is listed** needs a user.

Prefer the first one for a site that is mostly private: a page that you forget
is closed.

```python
from wolf.app.middlewares import NoAnonymous, Protected


private = NoAnonymous(login_url="/login", allowed_urls={"/register", "/about"})
public = Protected(login_url="/login", protected_urls={"/admin", "/account"})
```

- A URL stands for itself and for all that is below: `/admin` protects
  `/admin/users`, but not `/administration`.
- They are paths inside the application, without its prefix.
- What is under `login_url` is always open, in both: a login can take several
  pages, such as `/login/code`. With `Protected`, this comes before the
  protected URLs.
- Without a `login_url`, the answer is a 401 instead of a redirection.
- Everything is under `/`: allowing it opens the whole site. This is accepted,
  with a warning.

They read `request.get(User, default=None)`: the user is given by an
[authenticator](services.md#users-sessionauthenticator). They tell who is
known, not who can do what: see [the pipeline](#for-some-views-only) for the
permissions.

### A login page

The users of this example are in a dict, with their passwords as they were
typed. **A real application only stores the hash of a password**, and checks it
in a source of its own.

```python
from authsources.authenticator import Authenticator
from authsources.sources.mapping import DictSource, Fetch, Login
from wolf.app.services.auth import SessionAuthenticator


site = Application(
    resolver=RouteResolver(), middlewares=(http_session, private))
site.use(SessionAuthenticator(user_key="user", sources={
    "staff": DictSource(
        {"ana": {"password": "secret"}},
        title="Staff", description="Those who work here",
        actions=(Login, Fetch)),
}))
route = site.resolver.router.register

LOGIN = """<form method="post">
  <input name="username" /><input name="password" type="password" />
  <button>Login</button>
</form>"""


@route("/")
def home(request):
    return Response.json(request.get(User).id)


@route("/login")
def login_page(request):
    return Response.html(LOGIN)


@route("/login", methods=["POST"])
def login(request):
    form = dict(request.data.form or ())
    authenticator = request.get(Authenticator)
    source_id, user = authenticator.challenge(request, {
        "username": form.get("username", ""),
        "password": form.get("password", ""),
    })
    if user is None:
        return Response.html(LOGIN, status=403)
    authenticator.remember(request, source_id, user)
    return Response.redirect(request.application_uri)


@route("/logout", methods=["POST"])
def logout(request):
    request.get(Authenticator).forget(request)
    return Response.redirect(request.application_uri)


client = TestApp(site)
assert client.get("/", status=303).headers["Location"] == "/login"

client.post("/login", {"username": "ana", "password": "wrong"}, status=403)
client.post("/login", {"username": "ana", "password": "secret"}, status=303)
assert client.get("/").json == "ana"

client.post("/logout", status=303)
client.get("/", status=303)
```

The id of the HTTP session changes at the login and at the logout: someone who
knew the previous one gains nothing.

wolf has no protection against the requests forged by another site, but the
`SameSite` of the cookie. The forms of
[wolf_form](https://github.com/WolfSGI/wolf_form) have a token for this.

## `CORS`

It lets the scripts of another site read the responses:

```python
from kettu.cors import CORSPolicy
from wolf.app.middlewares import CORS


api = Application(resolver=RouteResolver(), middlewares=(
    CORS(policy=CORSPolicy(
        origin="https://app.example.com",
        methods=["GET", "POST"],
        allow_headers=["Content-Type"],
        credentials=True,
        max_age=600)),
))

answer = TestApp(api).get("/unknown", status=404)
assert answer.headers["Access-Control-Allow-Origin"] == (
    "https://app.example.com")
```

- The headers are also on the errors, as here, and on the unexpected ones: the
  script would otherwise not know what happened.
- All the `OPTIONS` requests are answered here. A view for `OPTIONS` is never
  called.
- It has to be the first middleware: the errors of those before it have no such
  headers.
- `CORSPolicy()` alone accepts any origin. `credentials` then needs an explicit
  one.

## The WSGI middlewares

They wrap an `Application`, a `Mapping`, or any WSGI application. What you give
to the server is the result.

### `TrustedHosts`

The client chooses the `Host` of its request, and the absolute URLs are made
with it. In a mail that resets a password, that would be the link of someone
else. List the hosts you answer to. Any other one receives a 400:

```python
from wolf.wsgi.hosts import TrustedHosts


wsgi_app = TrustedHosts(app, hosts=("example.com", ".example.org"))

client = TestApp(wsgi_app)
client.get("/", headers={"Host": "example.com"})
client.get("/", headers={"Host": "www.example.org:8080"})
client.get("/", headers={"Host": "www.example.com"}, status=400)
```

- `.example.org` is this domain and its subdomains.
- The names are in lowercase, without a port: any port is accepted.
- `hosts` is a tuple, even with a single name: `("example.com",)`.

### `ProxyMiddleware`

Behind a proxy, such as nginx, the server sees the address, the host and the
scheme of the proxy. This one restores those of the client, from the
`X-Forwarded-*` headers:

```python
from wolf.wsgi.proxy import ProxyMiddleware


@app.resolver.router.register("/me")
def me(request):
    return Response.json([request.remote_addr, request.application_uri])


wsgi_app = ProxyMiddleware(TrustedHosts(app, hosts=("example.com",)))

assert TestApp(wsgi_app).get("/me", headers={
    "X-Forwarded-For": "203.0.113.7",
    "X-Forwarded-Proto": "https",
    "X-Forwarded-Host": "example.com",
}).json == ["203.0.113.7", "https://example.com"]
```

- **Only use it behind a proxy that sets these headers.** Otherwise, the client
  chooses its own address.
- `TrustedHosts` goes inside, to check the final host.
- `x_for`, `x_proto`, `x_host`, `x_port` and `x_prefix` tell how many proxies
  add a value to each header: `1` by default. With `0`, the header is ignored:
  do it for those that your proxy doesn't set.
- `X-Forwarded-Prefix` becomes the `root_path` of the request.
- The original values are in `environ["proxymiddleware.canonical"]`.

## API

| Class | Module |
|-------|--------|
| `HTTPSession`, `NoAnonymous`, `Protected`, `CORS` | `wolf.app.middlewares` |
| `TrustedHosts(app, hosts)` | `wolf.wsgi.hosts` |
| `ProxyMiddleware(app, x_for=1, x_proto=1, x_host=1, x_port=1, x_prefix=1)` | `wolf.wsgi.proxy` |

The arguments of the first four are given by name.

- `wolf.pipeline.chain_wrap(chain, endpoint)`: wrap a function with some
  middlewares, the first one being called first. This is what the application
  and the `pipeline` of a view use.

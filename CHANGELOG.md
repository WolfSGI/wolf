# Changelog

## 0.1 (unreleased)

wolf has not been released yet. This tells what changed on 2026-12-25, for the
applications made with an earlier version of the repository.

### Breaking changes

**Modules**

- The resolvers are in `wolf.resolvers`, instead of `wolf.abc.resolvers` and
  `wolf.app.resolvers`:
  - `RouteResolver` and `Router` in `wolf.resolvers.routing`
  - `TrajectResolver`, `ContextRegistry` and `ViewRegistry` in
    `wolf.resolvers.traject`
  - `TraversingResolver` and `Publisher` in `wolf.resolvers.traversing`
  - `Params`, `Extra` and `Located` in `wolf.resolvers`
- `wolf.app.render` is merged into `wolf.rendering`. Replace it in
  `from wolf.app.render import html, json, renderer`.
- `wolf.container` is removed.
- `wolf.abc.identity` is removed, with its `anonymous` user. Without a user,
  `request.get(User, default=None)` returns `None`.

**Request**

- `request.context` is renamed `request.services`.
- `with request(registry)` is replaced by `with request.bind(registry)`.
- Without its services, `request.get` raises a `RuntimeError`, instead of a
  `NotImplementedError`.
- `accept`, `accept_language`, `authorization`, `content_length`, `range` and
  the `if_*` are read from `request.headers`: `request.headers.accept`. The
  `if_*` that are missing are `None`.
- `Request` doesn't accept `response_cls` as an argument anymore: this is an
  attribute of the class. Give your own class to the application, with
  `Application(request_cls=MyRequest)`.

**Response**

- `Response.to_json(200, data)` is replaced by `Response.json(data)`.
- `Response.html(200, body)` is replaced by `Response.html(body)`.
- In `Response.html`, `Response.json` and `Response.redirect`, `status` and
  `headers` are given by name: `Response.redirect(url, status=302)`. The
  former `code` is named `status`.
- `Response.redirect` doesn't accept a `body` anymore, and needs a location.
- `FileWrapperResponse` is a `Response`. Its file is in `body`, and its
  `block_size` is given by name.
- A response without a body is empty. It used to have the description of its
  status.

**Services**

- A service that saves the data of the request when it is closed, or that does
  something that can't be undone, has to declare it on its factory, with
  `@closing(Phase.COMMIT)` or `@closing(Phase.AFTER_COMMIT)`. It then receives
  the error of the request, a `HTTPError` included, and can give up. The
  others are closed as if nothing had failed. See `wolf.app.container`.
- The SQL session of `wolf_sql` is committed in `Phase.COMMIT`, unless the
  request has failed.
- `PostOffice` sends the mails after the SQL commit, in `Phase.AFTER_COMMIT`,
  and doesn't send those of a request that failed. A `HTTPError` is a failure:
  return a response to refuse something and still send them.
- When a service fails while it is closed, like a SQL commit, the client
  receives a 500. The error was only logged.
- The phases don't concern what a middleware saves, before the services are
  closed: the HTTP session, or the transaction of the `transaction` module.

**HTTP sessions and authorization**

- `HTTPSession` saves the HTTP session for any response, a 4xx included. It
  only used to save it below 400. An error still prevents it.
- Without a `TTL`, the cookie of the HTTP session lasts as long as the
  sessions of the store, instead of one hour.
- This cookie is only sent to the host that gave it. Set `domain` to share it
  with the subdomains.
- The id of the HTTP session changes when a user logs in or out.
- `Protected` leaves open the login page, and what is under it.

**Resolvers and rendering**

- `register`, in the registries of the contexts and the views, takes `methods`
  before `pipeline`, as `Router` does.
- A layout is called with `view` and `context` by name: its parameters must
  have these names. Its template receives those of the page, as the templates
  of the slots do. They don't have to be returned anymore.
- The `resources` of `UI` are given in the order of the page, in a list. A
  `set` raises a `TypeError`.
- The path of a request is not decoded twice by `TraversingResolver`: `%2541`
  is `%41`, not `A`.
- Two views for the same path and the same method, with the same requirements
  and the same priority, raise a `ValueError`, when they are registered or
  merged. The second one was never used. The same goes for the factories of
  `ContextRegistry`.
- The `content_type` of an uploaded file is a string, not bytes.
- wolf requires kettu 0.6. A `%` in the value of a cookie is written `%25`: if
  you encoded your values before giving them to `response.cookies`, don't
  anymore.

**Nodes**

- An unexpected error in any node, like a `Mapping`, becomes a 500. It used to
  be raised again, for the server. Override `handle_exception` to return
  `None`, and it still is.
- In a `Mapping`, an application under `/` is found for a path that starts with
  two slashes, like `//page`. It was a 404.

### New features

- `request.url_for` returns the URL of a view, with any resolver.
- `TraversingResolver.path_for` is available.
- `TrajectResolver.path_for` accepts the `parent` of the target.
- `TrajectResolver.path_for` finds the URLs through the factories that are
  registered for a parent of a class, as the requests do. If one of them is a
  shorter way to the target than those used until now, the URL changes. It also
  accepts the factories that announce a union, or a parent of the target.
- The factories of `ContextRegistry` can have their annotations as text, with
  `from __future__ import annotations`: no URL was found through them. A name
  that is only imported under `TYPE_CHECKING` is now a `NameError`, when the
  factory is registered.
- `HTTPSession` warns when it has no `salt`: the HTTP sessions are lost at
  each restart.
- `app.errors` has the answers of an application to the errors, by type:
  `@app.errors.register(IntegrityError)`, or by status:
  `@app.errors.register(404)`. A handler receives the request and
  the error, once the services are closed. Without any, nothing changes: the
  errors are described in plain text. See
  [the errors](docs/nodes.md#the-errors).
- `Response.error(409, "It already exists.")` describes an error in plain text,
  and `Response.from_httperror(error)` a `HTTPError`. The errors of an
  application are made by its own `response_cls`: override `error` to give them
  another format.
- `ResourceManager` answers 304, without the file, when the browser already has
  it. The browser asks each time, unless another `cache_control` is given:
  `ResourceManager(repository, "/static", cache_control="max-age=3600")`.
- `ResourceManager` answers 412 when the condition of `If-Match` or
  `If-Unmodified-Since` is not met.
- `FileWrapperResponse`, and so `ResourceManager`, sends the part of a file that
  is asked for with `Range`: a download can be resumed, and a browser can move
  in a video. This is for a `Path`. `Accept-Ranges` changes it: `none` always
  sends the whole file, and `bytes` allows it for a `BytesIO`. See
  [sending a file](docs/response.md#sending-a-file).
- `FileWrapperResponse` reads blocks of 64 KB by default, instead of 4 KB: a
  large file is sent faster. `block_size` changes it.
- `TrustedHosts`, a WSGI middleware in `wolf.wsgi.hosts`, answers 400 to any
  other host: `TrustedHosts(app, hosts=("example.com", ".example.org"))`.
- A static file that changes while the application is running is sent whole:
  its `Content-Length` was the one of the start.
- A form with files whose boundary is between quotes, like
  `boundary="----=_Part_1"`, is read. It was a 400 for these clients, often
  written in Java.

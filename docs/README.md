# Documentation of wolf

The [README](../README.md) shows a first application and the path of a request.
These pages take each part in turn: first the concepts, then the API.

1. [Request](request.md): what the client sent, its body, and the parsers.
2. [Response](response.md): answering, refusing, streaming, sending a file.
3. [Services](services.md): the container, the closing phases, the components
   to install, and those that come with wolf.
4. [Middlewares](middlewares.md): the HTTP session, the access control, CORS,
   and the WSGI middlewares.
5. [Nodes](nodes.md): `Application`, `Mapping`, the errors and the events.
6. [Resolvers](resolvers.md): finding the view, and the URL of a view.
7. [Rendering](rendering.md): HTML, JSON, templates, layouts and slots.

To start, read the request, the response and `RouteResolver` in the resolvers.
The rest can wait until you need it.

## The ideas behind wolf

- **Everything is explicit.** There is no global application, no
  configuration file, and no module that is scanned. You create the objects
  and give them to each other.
- **The request leads to everything.** A view receives it, and
  `request.get(Something)` gives the service of this class. A class is the
  name of a service.
- **An answer is not a failure.** A returned `Response` is an answer, even a
  400: the work of the view is saved. A raised `HTTPError` is a failure:
  nothing is.
- **What can be merged is merged with `|`.** Routers, registries of views,
  interfaces: each module of an application can have its own.
- **The mistakes of the developer are not guarded against.** At most, a
  warning is logged. The mistakes of the client are always handled.

## Three things to tell apart

An application can have all of them at once:

| What                                       | Saved by                         | When |
|--------------------------------------------|----------------------------------|------|
| The HTTP session: the data of a visitor    | the `HTTPSession` middleware     | when the view has answered |
| The transaction of the `transaction` module, for the ZODB | a middleware of the application | when the view has answered |
| The SQL session, of `wolf_sql`             | the service, when it is closed   | after all the middlewares |

See [the closing phases](services.md#the-closing-phases).

## About the examples

The examples of a page follow each other, as a single module, and they are
executed by the tests of wolf. `TestApp`, of
[WebTest](https://docs.pylonsproject.org/projects/webtest/), calls an
application without a server.

[WolfExamples](https://github.com/WolfSGI/WolfExamples) has complete
applications.

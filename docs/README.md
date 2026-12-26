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

## In production

**Set the level of the log.** wolf logs with
[structlog](https://www.structlog.org), that the application configures. If it
doesn't, everything is formatted and printed, down to one `debug` line for each
404: that takes more than half of the time of the answer. Where the application
is made:

```py
import logging
import structlog


structlog.configure(
    wrapper_class=structlog.make_filtering_bound_logger(logging.INFO))
```

The unexpected errors are still logged, as `critical`. The refusals, like a 404
or a 403, are not: the access log of the server has them.

**Choose the number of threads.** With
[granian](https://github.com/emmett-framework/granian):

```
granian --interface wsgi --blocking-threads 12 --access-log hello:app
```

- `--blocking-threads` is how many requests are answered at the same time, in
  each process. The default is 512, for a single process. A request that uses
  the SQL session keeps its connection until its services are closed, and the
  engine of `wolf_sql` has 15 of them at most: beyond, the requests wait for a
  connection, and fail after 30 seconds. Don't go over 15.
- `--workers` starts several processes, each with its own threads and its own
  connections: the database has to accept them all. A ZODB file can only be
  opened by one.
- `--access-log` writes a line for each request. It is off by default.
- This command only imports the module: this is where
  [`on_init`](nodes.md#the-events) has to be sent, if a component needs it.

**List the hosts** that the application answers to, with
[`TrustedHosts`](middlewares.md#trustedhosts).

## About the examples

The examples of a page follow each other, as a single module, and they are
executed by the tests of wolf. `TestApp`, of
[WebTest](https://docs.pylonsproject.org/projects/webtest/), calls an
application without a server.

[WolfExamples](https://github.com/WolfSGI/WolfExamples) has complete
applications.

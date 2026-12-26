# wolf

A WSGI framework: routing, services, middlewares and rendering, that you
assemble explicitly.

wolf is not released yet. It needs Python 3.13 or later, and is installed from
its repository:

```
pip install git+https://github.com/WolfSGI/wolf.git
```

If you come from an earlier version, read the [changelog](CHANGELOG.md).

## What makes it different

**You choose how a path becomes a view.** wolf has three resolvers: by the path
alone, by factories that make an object from the path, or from object to object
in a tree. They share the same vocabulary: views are registered, merged,
filtered and linked to in the same way. See
[Choosing a resolver](#choosing-a-resolver), or write yours: it is a class with
a `resolve` method.

**When the path is followed from object to object, each class has its own
rules.** A *consumer* tells how to go from an object to the next one. It is
registered for a class, outside of it: your models know nothing about URLs. It
can take several names of the path at once, and several consumers can complete
each other on the same class.

This idea comes from Dawnlight, by Martijn Faassen, and from Cromlech, the
framework that used it.

## A first application

```python
from html import escape
from wolf.app import Application
from wolf.app.response import Response
from wolf.resolvers.routing import RouteResolver


app = Application(resolver=RouteResolver())


@app.resolver.router.register("/hello/{name}")
def hello(request):
    name = escape(request.route.params["name"])
    return Response.html(f"Hello {name}")
```

`app` is a WSGI application, for any WSGI server. We use
[granian](https://github.com/emmett-framework/granian). If this file is
`hello.py`:

```
pip install granian
granian --interface wsgi --blocking-threads 4 hello:app
```

`--blocking-threads` is how many requests are answered at the same time. By
default, there can be hundreds of them: with a database, stay below the number
of its connections.

Then open <http://localhost:8000/hello/you>.

In production, list the hosts it answers to. The client chooses the host, and
the absolute URLs are made with it. Any other host gets a 400:

```python
from wolf.wsgi.hosts import TrustedHosts


wsgi_app = TrustedHosts(app, hosts=("example.com", ".example.org"))
```

`.example.org` is this domain and its subdomains. Give `wsgi_app` to the server,
instead of `app`.

The log and the threads have to be set too: see
[In production](docs/README.md#in-production).

## The path of a request

1. The *sinks* come first: other WSGI applications, each under its own path,
   like the static files. If one of them matches, it answers alone.
2. The `Request` is created, then bound to its services. `request.get` gives
   them, by class. A service is created when it is first asked for.
3. The middlewares are called, the first of the list first: `HTTPSession`,
   `NoAnonymous`, `CORS`, or yours.
4. The resolver finds the view and calls it.
5. The view returns a `Response`, or raises a `HTTPError` to refuse. The
   `html`, `json` and `renderer` decorators of `wolf.rendering` make the
   response from a string or a dict.
6. The middlewares receive the response, in the reverse order. `HTTPSession`
   saves the HTTP session here.
7. The services are closed. `wolf_sql` commits its SQL session here, unless the
   request has failed.
8. The response is sent.

Any unexpected error, from the second step to the seventh, becomes a 500. The
application can have [its own answers](#answering-to-the-errors) to the errors:
they are given after the seventh step, once the services are closed. What is
saved, when, and what a failure cancels are described in
[`wolf.app.container`](src/wolf/app/container.py).

## Answering to the errors

The errors are described in plain text, unless the application has its own
answer, for a status or for a type of error:

```python
class OutOfStock(Exception):
    pass


@app.errors.register(404)
def not_found(request, error):
    return Response.html("<h1>There is nothing here.</h1>", status=404)


@app.errors.register(OutOfStock)
def out_of_stock(request, error):
    return Response.error(409, f"There is no {error} left.")


@app.resolver.router.register("/buy/{name}")
def buy(request):
    raise OutOfStock(request.route.params["name"])
```

A view, or a function that it calls, only has to raise the error. See
[the errors](docs/nodes.md#the-errors) for a page with the layout, and for the
unexpected ones.

## Services

A component is installed with `app.use`, and registers the services it gives:

```python
from pathlib import Path
from wolf.app.services.post import Mailman, PostOffice


app.use(PostOffice(Path("mails")))


@app.resolver.router.register("/contact", methods=["POST"])
def contact(request):
    request.get(Mailman).post(
        "me@example.com", ["you@example.com"], "Hello", "A text.")
    return Response.redirect(request.application_uri)
```

The mails are put in the `mails` folder, a `Maildir`: another program sends
them.

## Choosing a resolver

| Resolver             | Module                     | How it finds the view |
|----------------------|----------------------------|-----------------------|
| `RouteResolver`      | `wolf.resolvers.routing`   | by the path alone |
| `TrajectResolver`    | `wolf.resolvers.traject`   | the path gives an object, made by a factory, then a view for its class |
| `TraversingResolver` | `wolf.resolvers.traversing`| the path is followed from object to object, like folders, then a view for the class of the last one |

Start with `RouteResolver`. `TrajectResolver` suits the objects of a SQL
database, and `TraversingResolver` a tree of objects, like the ZODB.

## Going further

- [The documentation](docs/README.md): the concepts and the API, part by part.
- [WolfExamples](https://github.com/WolfSGI/WolfExamples): complete
  applications, with each of the resolvers.
- [wolf_sql](https://github.com/WolfSGI/wolf_sql): a SQL session for each
  request, with SQLModel.
- [wolf_form](https://github.com/WolfSGI/wolf_form): forms, with deform.
- [wolf_jwt](https://github.com/WolfSGI/wolf_jwt): signed tokens.

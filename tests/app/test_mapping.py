import pytest
from kettu.exceptions import HTTPError
from pathlib import PurePosixPath
from wolf.app.nodes import Mapping


def basic_app(environ, start_fn):
    start_fn('200 OK', [('Content-Type', 'text/plain')])
    return [b"Hello World!\n"]


def other_app(environ, start_fn):
    start_fn('200 OK', [('Content-Type', 'text/plain')])
    return [b"Something else\n"]


def third_app(environ, start_fn):
    start_fn('200 OK', [('Content-Type', 'text/plain')])
    return [b"Something else entirely\n"]


def test_mapping_instanciation():
    node = Mapping(test=basic_app)
    assert node == {'/test': basic_app}

    node = Mapping({"/test": basic_app})
    assert node == {'/test': basic_app}

    node = Mapping({"/": basic_app})
    assert node == {'/': basic_app}

    node = Mapping({"////": basic_app})
    assert node == {'/': basic_app}


def test_mapping_update():
    node = Mapping({"/test": basic_app})
    with pytest.raises(TypeError):
        node.update({1: basic_app})

    node.update({'/test': other_app})
    assert node['/test'] is other_app


def test_mapping_set_default():
    node = Mapping()
    node.setdefault('/test', basic_app)
    assert node['/test'] is basic_app


def test_mapping_items():
    node = Mapping({"/test": basic_app, '/other': other_app})
    assert list(node.items()) == [
        ('/test', basic_app),
        ('/other', other_app)
    ]


def test_mapping_repr():
    node = Mapping({"/test": basic_app, '/other': other_app})
    assert repr(node) == (
        f"{{'/test': {basic_app}, '/other': {other_app}}}"
    )


def test_mapping_set_del_item():
    node = Mapping()
    node['/'] = basic_app
    assert node == {'/': basic_app}

    node['test'] = basic_app
    assert node == {
        '/': basic_app,
        '/test': basic_app
    }

    del node['/']
    assert node == {'/test': basic_app}

    node['/'] = basic_app
    assert node == {'/': basic_app, '/test': basic_app}

    script = node.pop('/')
    assert script is basic_app
    assert node == {'/test': basic_app}


@pytest.mark.parametrize("written", ("test", "/test", "/test/"))
@pytest.mark.parametrize("read", (
    "test", "/test", "/test/", PurePosixPath("test")))
def test_mapping_same_path_when_reading(written, read):
    node = Mapping({written: basic_app})
    assert node[read] is node.get(read) is basic_app
    assert read in node
    assert node.setdefault(read, other_app) is basic_app
    assert node.pop(read) is basic_app
    assert read not in node
    assert node.get(read) is None
    with pytest.raises(KeyError):
        node[read]

    node[written] = basic_app
    del node[read]
    assert node == {}


def test_mapping_resolve():
    environ = {'SCRIPT_NAME': '', 'PATH_INFO': '/no'}
    node = Mapping({"/test": basic_app})
    with pytest.raises(HTTPError) as exc:
        node.resolve(environ)
    assert exc.value.status == 404

    environ = {'SCRIPT_NAME': '', 'PATH_INFO': '/test'}
    node = Mapping({"/test": basic_app})
    assert node.resolve(environ) is basic_app
    assert environ == {'PATH_INFO': '/', 'SCRIPT_NAME': '/test'}

    environ = {'SCRIPT_NAME': '', 'PATH_INFO': '/'}
    node = Mapping({"/": basic_app})
    assert node.resolve(environ) is basic_app
    assert environ == {'PATH_INFO': '/', 'SCRIPT_NAME': ''}


def test_mapping_competing_apps():
    environ = {'SCRIPT_NAME': '', 'PATH_INFO': '/backend'}
    node = Mapping({"/": basic_app, "/backend": other_app})
    assert node.resolve(environ) is other_app
    assert environ == {'PATH_INFO': '/', 'SCRIPT_NAME': '/backend'}


def test_mapping_incomplete_name():
    node = Mapping({
        "/": basic_app,
        "/backend_app": other_app,
        "/backend_api/test": other_app,
        "/backend": third_app
    })
    environ = {'SCRIPT_NAME': '', 'PATH_INFO': '/back'}
    assert node.resolve(environ) is basic_app
    assert environ == {'PATH_INFO': '/back', 'SCRIPT_NAME': ''}

    environ = {'SCRIPT_NAME': '', 'PATH_INFO': '/backend_app'}
    assert node.resolve(environ) is other_app
    assert environ == {'PATH_INFO': '/', 'SCRIPT_NAME': '/backend_app'}


def test_mapping_name_overspill():
    node = Mapping({
        "/": basic_app,
        "/backend": other_app
    })
    environ = {'SCRIPT_NAME': '', 'PATH_INFO': '/backender'}
    assert node.resolve(environ) is basic_app
    assert environ == {'PATH_INFO': '/backender', 'SCRIPT_NAME': ''}


def test_nested_mapping():
    from unittest.mock import Mock

    start_response = Mock()

    environ = {'SCRIPT_NAME': '', 'PATH_INFO': '/no'}
    node = Mapping({"/some":  Mapping({'/thing': basic_app})})
    b"".join(node(environ, start_response))
    assert start_response.call_args.args[0] == '404 Not Found'
    assert environ == {'SCRIPT_NAME': '', 'PATH_INFO': '/no'}
    start_response.reset()

    environ = {'SCRIPT_NAME': '', 'PATH_INFO': '/some'}
    node = Mapping({"/some":  Mapping({'/thing': basic_app})})
    node(environ, start_response)
    assert start_response.call_args.args[0] == '404 Not Found'
    assert environ == {'SCRIPT_NAME': '/some', 'PATH_INFO': '/'}
    start_response.reset()

    environ = {'SCRIPT_NAME': '', 'PATH_INFO': '/some/thing'}
    node = Mapping({"/some":  Mapping({'/thing': basic_app})})
    response = node(environ, start_response)
    assert list(response) == [b'Hello World!\n']
    assert environ == {'PATH_INFO': '/', 'SCRIPT_NAME': '/some/thing'}


@pytest.mark.parametrize("path, script_name, path_info", (
    ("/backend/a/b", "/backend", "/a/b"),
    ("/backend//a/./b/", "/backend", "/a/b"),
    ("/backend/../a", "/backend", "/../a"),
    ("/./backend/", "/backend", "/"),
))
def test_mapping_environ(path, script_name, path_info):
    environ = {'SCRIPT_NAME': '/root', 'PATH_INFO': path}
    node = Mapping({"/backend": basic_app})
    assert node.resolve(environ) is basic_app
    assert environ == {
        'SCRIPT_NAME': f"/root{script_name}", 'PATH_INFO': path_info}


@pytest.mark.parametrize("environ", (
    {}, {'PATH_INFO': ''}, {'SCRIPT_NAME': '', 'PATH_INFO': ''}))
def test_mapping_environ_with_missing_variables(environ):
    # A server can omit them when they are empty.
    node = Mapping({"/": basic_app})
    assert node.resolve(environ) is basic_app
    assert environ['PATH_INFO'] == '/'

    environ = {'PATH_INFO': '/test/a'}
    node = Mapping({"/test": basic_app})
    assert node.resolve(environ) is basic_app
    assert environ == {'SCRIPT_NAME': '/test', 'PATH_INFO': '/a'}


def test_mapping_find():
    environ = {'SCRIPT_NAME': '', 'PATH_INFO': '/no'}
    node = Mapping({"/test": basic_app})
    assert node.find(environ) is None
    assert environ == {'SCRIPT_NAME': '', 'PATH_INFO': '/no'}

    environ['PATH_INFO'] = '/test'
    assert node.find(environ) is basic_app


@pytest.mark.parametrize("path", ("//a", "///a", "/a/", "/./a"))
def test_mapping_find_at_the_root(path):
    environ = {'PATH_INFO': path}
    assert Mapping({"/": basic_app}).find(environ) is basic_app
    assert environ.get('SCRIPT_NAME', '') == ''


@pytest.mark.parametrize("path, found, script_name, path_info", (
    # The most complete path wins.
    ("/a/b/c", "/a/b/c", "/a/b/c", "/"),
    ("/a/b/c/d", "/a/b/c", "/a/b/c", "/d"),
    ("/a/b", "/a/b", "/a/b", "/"),
    ("/a/b/d", "/a/b", "/a/b", "/d"),
    ("/a/b/d/a/b/c", "/a/b", "/a/b", "/d/a/b/c"),
    # A name is never cut.
    ("/a/b/cd", "/a/b", "/a/b", "/cd"),
    ("/a/bc", None, "", "/a/bc"),
    ("/a/b.css", None, "", "/a/b.css"),
    ("/a", None, "", "/a"),
    ("/x/a/b", None, "", "/x/a/b"),
))
@pytest.mark.parametrize("prefix", ("", "/nested"))
@pytest.mark.parametrize("with_root", (False, True))
@pytest.mark.parametrize("registered", (
    ("/a/b", "/a/b/c"), ("/a/b/c", "/a/b")))
def test_mapping_most_complete_path(
        registered, with_root, prefix, path, found, script_name, path_info):
    # A string is enough here: `find` doesn't call the script.
    node = Mapping({name: name for name in registered})
    if with_root:
        node["/"] = "/"
        found = found or "/"

    environ = {'SCRIPT_NAME': '', 'PATH_INFO': prefix + path}
    if prefix:
        assert Mapping({prefix: node}).find(environ) is node
    assert node.find(environ) == found
    assert environ == {
        'SCRIPT_NAME': prefix + script_name, 'PATH_INFO': path_info}

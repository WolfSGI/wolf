import pytest
from wolf.app.response import Response


PROBLEM = {"Content-Type": "application/problem+json"}


@pytest.mark.parametrize("data, body", (
    ({"name": "é"}, '{"name":"é"}'),
    ([1, None], "[1,null]"),
    ("text", '"text"'),
))
def test_json(data, body):
    response = Response.json(data)
    assert (response.status, response.body) == (200, body.encode())
    assert response.headers == {"Content-Type": "application/json"}


def test_json_with_another_type():
    response = Response.json({"title": "Conflict"}, 409, PROBLEM)
    assert response.status == 409
    assert response.headers == PROBLEM


def test_html():
    response = Response.html("<p>é</p>", headers={"X-Name": "value"})
    assert (response.status, response.body) == (200, "<p>é</p>")
    assert response.headers == {
        "Content-Type": "text/html;charset=utf-8", "X-Name": "value"}
    xhtml = {"Content-Type": "application/xhtml+xml"}
    assert Response.html("<p/>", 404, xhtml).headers == xhtml


def test_redirect():
    response = Response.redirect("/login")
    assert (response.status, response.body) == (303, None)
    assert response.headers == {"Location": "/login"}
    assert Response.redirect("/login", status=307).status == 307
    with pytest.raises(ValueError, match="200: unknown redirection code."):
        Response.redirect("/login", status=200)


@pytest.mark.parametrize("name", ("json", "html", "redirect"))
def test_constructors_of_a_subclass(name):
    class MyResponse(Response):
        pass

    assert type(getattr(MyResponse, name)("/")) is MyResponse

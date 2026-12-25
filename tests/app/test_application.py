from wolf.app import Application
from wolf.resolvers.routing import RouteResolver


def test_application_is_only_equal_to_itself():
    resolver = RouteResolver()
    first, second = Application(resolver=resolver), Application(
        resolver=resolver)
    assert first == first
    assert first != second
    assert {first: 1, second: 2}[second] == 2

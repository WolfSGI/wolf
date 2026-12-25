import structlog
from pathlib import PurePosixPath
from functools import wraps
from dataclasses import dataclass, field
from authsources.identity import User
from kettu.exceptions import HTTPError
from wolf.abc.request import RequestProtocol
from wolf.abc.response import ResponseProtocol


logger = structlog.get_logger("wolf.app.middlewares.authorization")


def is_under(path: str, urls: frozenset[PurePosixPath]) -> bool:
    """Whether a path is one of the URLs, or is below one of them."""
    path = PurePosixPath(path)
    return not urls.isdisjoint((path, *path.parents))


def refuse_anonymous(
        request: RequestProtocol, login_url: str | None
) -> ResponseProtocol | None:
    """Lead to the login page, if there is one. A known user is accepted."""
    if request.get(User, default=None) is not None:
        return None
    if login_url is None:
        raise HTTPError(401)
    return request.response_cls.redirect(request.root_path + login_url)


@dataclass(kw_only=True)
class NoAnonymous:
    """Everything needs a user, except what is under the allowed URLs.

    Everything is under "/": allowing it opens the whole site, not only the
    home page. This is accepted, with a warning.
    """
    allowed_urls: set[str] = field(default_factory=set)
    login_url: str | None = None

    def __post_init__(self):
        allowed = {PurePosixPath(url) for url in self.allowed_urls}
        if self.login_url is not None:
            allowed.add(PurePosixPath(self.login_url))
        self.unprotected = frozenset(allowed)
        if is_under("/", self.unprotected):
            logger.warning(
                "NoAnonymous allows '/': the whole site is open to anyone.")

    def __call__(self, handler):
        @wraps(handler)
        def checker(
                request: RequestProtocol, *args, **kwargs
        ) -> ResponseProtocol:
            if not is_under(request.path, self.unprotected):
                refusal = refuse_anonymous(request, self.login_url)
                if refusal is not None:
                    return refusal
            return handler(request, *args, **kwargs)

        return checker


@dataclass(kw_only=True)
class Protected:
    """Only what is under the protected URLs needs a user.

    The login page is open, and so is what is under it, for a login in several
    steps. This comes first: a protected URL under the login page is open, and
    `login_url="/"` opens the whole site. This is accepted, with a warning.
    """
    protected_urls: set[str] = field(default_factory=set)
    login_url: str | None = None

    def __post_init__(self):
        self.protected = frozenset(
            PurePosixPath(url) for url in self.protected_urls)
        self.unprotected = frozenset(
            () if self.login_url is None else (PurePosixPath(self.login_url),))
        if is_under("/", self.unprotected):
            logger.warning(
                "Protected has '/' as its login URL: the whole site is open "
                "to anyone.")

    def __call__(self, handler):
        @wraps(handler)
        def checker(
                request: RequestProtocol, *args, **kwargs
        ) -> ResponseProtocol:
            if (is_under(request.path, self.protected)
                    and not is_under(request.path, self.unprotected)):
                refusal = refuse_anonymous(request, self.login_url)
                if refusal is not None:
                    return refusal
            return handler(request, *args, **kwargs)

        return checker

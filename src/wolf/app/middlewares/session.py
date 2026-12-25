import structlog
import itsdangerous
from dataclasses import dataclass, field
from http_session.cookie import SameSite, HashAlgorithm, SignedCookieManager
from http_session import Store, Session
from wolf.abc.request import RequestProtocol
from wolf.abc.response import ResponseProtocol


logger = structlog.get_logger("wolf.app.middlewares.session")


# In seconds, for the cookies of a store whose sessions never expire.
DEFAULT_TTL = 3600


@dataclass(kw_only=True)
class HTTPSession:
    """Give a HTTP session to each request, and keep it between them.

    A response saves the HTTP session, whatever its status. An error doesn't,
    a `HTTPError` included. The SQL session follows the same rule, but later:
    it is committed when the services are closed. See `wolf.app.container`.

    The cookie lasts as long as the session in the store: without a `TTL`, it
    uses the one of the store. Both are extended by the requests that use the
    session, and only by them.

    The cookie is only sent to the host that gave it. A `domain` shares it
    with all its subdomains.
    """
    store: Store
    # They sign the cookies: they must not end up in a log.
    secret: str = field(repr=False)
    samesite: SameSite = SameSite.lax
    httponly: bool = True
    digest: str = HashAlgorithm.sha1.name
    TTL: int | None = None
    cookie_name: str = "sid"
    secure: bool = True
    save_new_empty: bool = False
    # Set it in production. Without one, it is random: the sessions are lost at
    # each restart, which is handy for tests, and the processes that are
    # started separately refuse the cookies of each other.
    salt: str | None = field(default=None, repr=False)
    domain: str | None = None

    def __post_init__(self):
        store_TTL = getattr(self.store, "TTL", None)
        if self.TTL is None:
            self.TTL = store_TTL or DEFAULT_TTL
        elif store_TTL and store_TTL != self.TTL:
            logger.warning(
                f"The session cookie lasts {self.TTL} seconds, but the store "
                f"keeps the sessions for {store_TTL} seconds.")
        if self.salt is None:
            logger.warning(
                "HTTPSession has no salt, a random one is used: the sessions "
                "will be lost at the next restart, and are not shared with "
                "the other processes. Set `salt` to keep them.")
        self.manager = SignedCookieManager(
            self.store,
            self.secret,
            salt=self.salt,
            digest=self.digest,
            TTL=self.TTL,
            cookie_name=self.cookie_name,
        )

    def get_known_id(self, request: RequestProtocol) -> str | None:
        """The session id of the cookie, if there is one and it is valid."""
        signed = request.cookies and request.cookies.get(self.cookie_name)
        if not signed:
            return None
        try:
            return str(self.manager.verify_id(signed), "utf-8")
        except itsdangerous.exc.BadSignature:
            # Expired, malformed, or signed with another secret.
            return None

    def __call__(self, handler):
        def http_session_middleware(
                request: RequestProtocol, *args, **kwargs
        ) -> ResponseProtocol:
            sid = self.get_known_id(request)
            new = sid is None
            if new:
                sid = self.manager.generate_id()

            session: Session = self.manager.session_factory(
                sid, self.manager.store, new=new
            )
            request.services.register_local_value(Session, session)
            response = handler(request, *args, **kwargs)

            if session.new and self.save_new_empty:
                session.save()

            if session.modified:
                session.persist()
                if session.sid != sid and self.store.get(sid):
                    # It was renewed: the previous one must not be used again.
                    # Some stores fail to delete what they don't have.
                    self.store.delete(sid)
            elif session.accessed and not session.new:
                # Nothing to save: only its lifetime is extended, like that of
                # the cookie.
                self.store.touch(session.sid)
            else:
                # Unused, or new and empty: the cookie is not extended either.
                return response

            response.cookies[self.cookie_name] = self.manager.cookie(
                session.sid,
                request.root_path or "/",
                self.domain,
                secure=self.secure,
                samesite=self.samesite,
                httponly=self.httponly,
            )
            return response

        return http_session_middleware

import structlog
import itsdangerous
from functools import wraps
from dataclasses import dataclass, field
from http_session.cookie import SameSite, HashAlgorithm, SignedCookieManager
from http_session import Store, Session


logger = structlog.get_logger("wolf.app.middlewares.session")


@dataclass(kw_only=True)
class HTTPSession:
    store: Store
    # They sign the cookies: they must not end up in a log.
    secret: str = field(repr=False)
    samesite: SameSite = SameSite.lax
    httponly: bool = True
    digest: str = HashAlgorithm.sha1.name
    TTL: int = 3600
    cookie_name: str = "sid"
    secure: bool = True
    save_new_empty: bool = False
    salt: str | None = field(default=None, repr=False)
    domain: str | None = None

    def __post_init__(self):
        self.manager = SignedCookieManager(
            self.store,
            self.secret,
            salt=self.salt,
            digest=self.digest,
            TTL=self.TTL,
            cookie_name=self.cookie_name,
        )

    def get_known_id(self, request) -> str | None:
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
        @wraps(handler)
        def http_session_middleware(request, *args, **kwargs):
            sid = self.get_known_id(request)
            new = sid is None
            if new:
                sid = self.manager.generate_id()

            session: Session = self.manager.session_factory(
                sid, self.manager.store, new=new
            )
            request.context.register_local_value(Session, session)
            response = handler(request, *args, **kwargs)

            if session.new and self.save_new_empty:
                session.save()

            if session.modified and response.status < 400:
                session.persist()
            elif session.accessed and not session.new:
                # Nothing to save: only its lifetime is extended, like that of
                # the cookie.
                self.store.touch(session.sid)
            elif session.new and not session.modified:
                return response

            response.cookies[self.cookie_name] = self.manager.cookie(
                session.sid,
                request.root_path or "/",
                self.domain or request.domain,
                secure=self.secure,
                samesite=self.samesite,
                httponly=self.httponly,
            )
            return response

        return http_session_middleware

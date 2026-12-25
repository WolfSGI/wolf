import typing as t
import structlog
from uuid import uuid4
from http_session import Session
from authsources.authenticator import Authenticator
from authsources.protocols import Challenge, Preflight, Getter
from authsources.source import Source
from authsources.identity import User
from wolf.app.pluggability import Installable
from wolf.app.request import Request


logger = structlog.get_logger("wolf.app.services.auth")


class AuthenticationInfo(t.TypedDict):
    source_id: str
    user_id: str


class BaseAuthenticator(Installable, Authenticator):

    sources: dict[str, Source]

    def __init__(self, sources: t.Mapping[str, Source] | None = None):
        self.sources = dict(sources or {})

    def install(self, application):
        application.services.register_value(Authenticator, self)
        application.services.register_factory(
            User,
            lambda svcs_container: self.identify(
                svcs_container.get(Request)
            )
        )

    def challenge(
            self, request: Request, credentials: dict
    ) -> tuple[str, User] | tuple[None, None]:
        for source_id, source in self.sources.items():
            if Challenge in source:
                bound = source.bind(request=request)
                action = bound.get(Challenge)
                user = action.challenge(credentials)
                if user is not None:
                    return source_id, user
        return None, None

    def identify(self, request) -> User | None:
        for source in self.sources.values():
            if action := source.get(Preflight):
                logger.info(f'Preflight found: {source.title}')
                user = action.preflight(request)
                if user is not None:
                    logger.info(
                        f'Preflight user found by {source.title}: {user}.')
                    return user
                logger.info('Authentication preflight unsuccessful.')

        logger.info('Authentication initiated.')
        if (info := self.get_stored_info(request)) is not None:
            source = self.sources.get(info['source_id'])
            if source is None:
                # The HTTP session can be older than the current configuration.
                logger.warning(f"Source {info['source_id']} is unknown.")
            elif Getter in source:
                bound = source.bind(request=request)
                action = bound.get(Getter)
                user = action.get(info['user_id'])
                if user is not None:
                    logger.info(
                        f"Source {info['source_id']} found: {user}")
                    return user
            else:
                logger.warning(
                    f"Source {info['source_id']}: No getter action.")

        return None

    def get_stored_info(self, request) -> AuthenticationInfo | None:
        pass

    def forget(self, request) -> None:
        pass

    def remember(self, request, source_id: str, user: User) -> None:
        pass


class SessionAuthenticator(BaseAuthenticator):
    user_key: str

    def __init__(self, *,
                 user_key, sources: t.Mapping[str, Source] | None = None):
        self.user_key = user_key
        super().__init__(sources=sources)

    def get_stored_info(
            self, request: Request) -> AuthenticationInfo | None:
        session = request.get(Session)
        return session.get(self.user_key, None)

    def renew(self, session: Session) -> None:
        """Change the id of the HTTP session, and keep its data.

        The one that logs in may not have received its id from us, but from
        someone who would then be logged in too. The middleware removes the
        previous session.
        """
        session.sid = str(uuid4())
        session.save()

    def forget(self, request: Request) -> None:
        session = request.get(Session)
        session.clear()
        self.renew(session)
        request.services.register_local_value(User, None)

    def remember(
            self, request: Request, source_id: str, user: User) -> None:
        session = request.get(Session)
        session[self.user_key] = AuthenticationInfo(
            user_id=user.id,
            source_id=source_id
        )
        self.renew(session)
        request.services.register_local_value(User, user)
        if source_id:
            request.services.register_local_value(
                Source, self.sources[source_id])

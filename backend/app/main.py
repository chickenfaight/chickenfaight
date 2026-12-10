import asyncio
from contextlib import asynccontextmanager, suppress
from collections.abc import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app.api.auth import router as auth_router
from app.api.body_limit import RequestBodyLimitMiddleware
from app.api.exception_handlers import register_exception_handlers
from app.api.matchmaking import router as matchmaking_router
from app.api.game import router as game_router
from app.api.users import router as users_router
from app.api.friends import router as friends_router
from app.api.blocks import router as blocks_router
from app.api.matches import router as matches_router
from app.api.arenas import router as arenas_router
from app.api.games import router as games_router
from app.api.ladders import router as ladders_router
from app.api.tips import router as tips_router
from app.api.challenge import router as challenge_router
from app.api.bilc import router as bilc_router
from app.api.admin import router as admin_router
from app.api.endpoints import router as endpoints_router
from app.api.notifications import router as notifications_router
from app.api.lobbies import router as lobbies_router, topics_router
from app.api.social import router as social_router
from app.config import settings
from app.services.auth_session import SESSION_LIFETIME
from app.db.migrate import migrate
from app.db.session import engine, SessionFactory
from app.services import result_outbox
from app.services.rewards import record_match
from app.services.bilc_connections import BilcConnections
from app.services.bilc_releases import BilcReleases
from app.services.matchmaking import Matchmaker
from app.services.lobbies import LobbyService
from app.services.social import SocialHub


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    await asyncio.to_thread(
        migrate,
        settings.database_url,
        allow_reset=settings.app_env == "development",
    )

    await result_outbox.pending_results._io(result_outbox.pending_results._prepare)

    bilc_connections = BilcConnections()
    app.state.bilc_connections = bilc_connections
    app.state.bilc_releases = BilcReleases()
    matchmaker = Matchmaker(bilc=bilc_connections)
    app.state.matchmaker = matchmaker
    social = SocialHub()
    app.state.social = social
    lobbies = LobbyService(social)
    app.state.lobbies = lobbies
    connect_lobbies(matchmaker, lobbies)

    async def write_result(report):
        async with SessionFactory() as session:
            await record_match(session, report)

    recovery = asyncio.create_task(result_outbox.pending_results.run(write_result))
    task = asyncio.create_task(matchmaker.run())

    try:
        yield
    finally:
        task.cancel()
        try:
            with suppress(asyncio.CancelledError):
                await task
        finally:
            try:
                await matchmaker.close()
                lobbies.close_all()
                social.close_all()
            finally:
                recovery.cancel()
                await asyncio.gather(recovery, return_exceptions=True)
                await engine.dispose()


def connect_lobbies(matchmaker: Matchmaker, lobbies: LobbyService) -> None:
    """A lobby's match ending returns its members to the lobby; a member leaving mid-match stops watching."""
    matchmaker.on_lobby_match_end = lobbies.match_ended
    watchers: set[asyncio.Task] = set()

    def stop_watching(match_id, user_id) -> None:
        if (engine := matchmaker.engines.get(match_id)) is not None and user_id in engine.watchers:
            task = asyncio.create_task(engine.drop_watcher(user_id))
            watchers.add(task)
            task.add_done_callback(watchers.discard)

    lobbies.left_during_match = stop_watching


# Interactive API docs and the OpenAPI schema map every route, so serve them only in development.
docs_enabled = settings.app_env == "development"
app = FastAPI(
    lifespan=lifespan,
    docs_url="/docs" if docs_enabled else None,
    redoc_url="/redoc" if docs_enabled else None,
    openapi_url="/openapi.json" if docs_enabled else None,
)

register_exception_handlers(app)

# Bound request reads before FastAPI can buffer and parse JSON for route dependencies.
app.add_middleware(RequestBodyLimitMiddleware)

# This signed cookie temporarily carries OAuth state during the redirect and
# later carries our local `user_id`. It restores sessions for HTTP and WebSocket
# connections alike. Use HTTPS-only cookies in production.
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret,
    max_age=int(SESSION_LIFETIME.total_seconds()),
    same_site="lax",
    https_only=settings.secure_cookies,
)

# Required when the browser frontend calls /auth/me or /auth/logout directly.
# WebSocket Origin validation is handled separately in auth/dependencies.py.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(matchmaking_router, prefix="/v1")
app.include_router(game_router, prefix="/v1")
app.include_router(users_router, prefix="/v1")
app.include_router(friends_router, prefix="/v1")
app.include_router(blocks_router, prefix="/v1")
app.include_router(matches_router, prefix="/v1")
app.include_router(arenas_router, prefix="/v1")
app.include_router(games_router, prefix="/v1")
app.include_router(ladders_router, prefix="/v1")
app.include_router(tips_router, prefix="/v1")
app.include_router(challenge_router, prefix="/v1")
app.include_router(bilc_router, prefix="/v1")
app.include_router(admin_router, prefix="/v1")
app.include_router(endpoints_router, prefix="/v1")
app.include_router(notifications_router, prefix="/v1")
app.include_router(lobbies_router, prefix="/v1")
app.include_router(topics_router, prefix="/v1")
app.include_router(social_router, prefix="/v1")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "healthy"}

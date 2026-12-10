import asyncio
import os
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from uuid import uuid4

import pytest
from unittest.mock import AsyncMock, patch
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app.api.rate_limit import reset_rate_limits
from app.auth.dependencies import get_current_user
from app.config import settings
from app.db.migrate import migrate, reset
from app.db.session import get_session
from app.engine.game_engine import GameEngine
from app.main import app
from app.models import InferenceAdapter, Ladder, Model, Provider, Rating, User
from app.models.ladder_rating import BYOM_LADDER_SLUG, CLOUD_LADDER_SLUG
from sqlalchemy import select
from app.services.bilc_connections import BilcConnections
from app.services.lobbies import LobbyService
from app.services.social import SocialHub
from app.services.bilc_releases import BilcReleases
from app.services.matchmaking import Matchmaker
from database_safety import require_test_database

if sys.platform == "win32":
    def pytest_asyncio_loop_factories():
        return {"selector": asyncio.SelectorEventLoop}


@pytest.fixture(autouse=True)
def no_match_delays(monkeypatch):
    monkeypatch.setattr(GameEngine, "RETRY_DELAY", 0)
    monkeypatch.setattr(GameEngine, "MATCH_INTRO_SECONDS", 0)
    monkeypatch.setattr(GameEngine, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(GameEngine, "SPEAKER_GAP_SECONDS", 0)
    monkeypatch.setattr(GameEngine, "TYPE_CHARS_PER_SECOND", 1e9)


@pytest.fixture(autouse=True)
def fresh_rate_limits() -> None:
    reset_rate_limits()


@pytest.fixture(autouse=True)
def no_match_recording(request):
    """Engine tests never write match results: `report_game` would use the real SessionFactory, which
    points at POSTGRES_URL. Tests of recording itself use `record_match` with the test database, or
    opt out with @pytest.mark.records_matches."""
    if request.node.get_closest_marker("records_matches"):
        yield
        return
    with patch("app.engine.game_engine.GameEngine.report_game", new=AsyncMock()):
        yield


@pytest.fixture(scope="session")
def test_database_url() -> str:
    if settings.test_database_url is None:
        if os.getenv("CI"):
            pytest.fail("CI requires TEST_POSTGRES_URL; database tests must not skip")
        pytest.skip("TEST_POSTGRES_URL is not set")
    return require_test_database(settings.test_database_url, settings.database_url)


@pytest.fixture(scope="session")
async def db_engine(test_database_url: str) -> AsyncIterator[AsyncEngine]:
    # Build the schema from the migrations (not create_all) so every run tests them.
    await asyncio.to_thread(reset, test_database_url)
    await asyncio.to_thread(migrate, test_database_url, allow_reset=False)
    engine = create_async_engine(test_database_url)
    yield engine
    await engine.dispose()


@pytest.fixture
async def db_session(db_engine: AsyncEngine) -> AsyncIterator[AsyncSession]:
    """A session inside an outer transaction that is rolled back after the test."""
    async with db_engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()


MakeUser = Callable[..., Awaitable[User]]


@pytest.fixture
def make_user(db_session: AsyncSession) -> MakeUser:
    async def make(tag: str | None = None) -> User:
        user = User(google_sub=f"test-{uuid4()}", tag=tag)
        db_session.add(user)
        # Commit (releases a savepoint) so a service's rollback can't undo seeded rows.
        await db_session.commit()
        return user

    return make


@pytest.fixture
async def client(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    """Unauthenticated client for the real app, backed by the test session."""

    async def test_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = test_session
    app.state.bilc_connections = BilcConnections(record_hello=AsyncMock())
    app.state.bilc_releases = BilcReleases(fetch=AsyncMock(return_value=None))  # never calls GitHub
    app.state.matchmaker = Matchmaker(bilc=app.state.bilc_connections)
    app.state.social = SocialHub()
    app.state.lobbies = LobbyService(app.state.social)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        yield http
    app.dependency_overrides.clear()


@pytest.fixture
def make_model(db_session: AsyncSession) -> Callable[..., Awaitable[Model]]:
    async def make(is_active: bool = True) -> Model:
        provider = Provider(
            slug=f'test-{uuid4()}',
            display_name='Test provider',
            base_url='https://example.invalid/v1',
            adapter=InferenceAdapter.OPENAI_COMPATIBLE,
        )
        db_session.add(provider)
        await db_session.flush()
        model = Model(
            provider_id=provider.id,
            api_model_id=f'test-{uuid4()}',
            display_name='Test model',
            is_active=is_active,
        )
        db_session.add(model)
        await db_session.commit()
        return model

    return make


async def get_or_add_ladder(session: AsyncSession, slug: str, kind: str) -> Ladder:
    """The migrations create both ladders, but a test may have removed them."""
    ladder = await session.scalar(select(Ladder).where(Ladder.slug == slug))
    if ladder is None:
        ladder = Ladder(slug=slug, display_name=slug, kind=kind, is_active=True)
        session.add(ladder)
        await session.flush()
    return ladder


@pytest.fixture
async def cloud_ladder(db_session: AsyncSession) -> Ladder:
    ladder = await get_or_add_ladder(db_session, CLOUD_LADDER_SLUG, "cloud")
    await db_session.commit()
    return ladder


@pytest.fixture
async def byom_ladder(db_session: AsyncSession) -> Ladder:
    ladder = await get_or_add_ladder(db_session, BYOM_LADDER_SLUG, "byom")
    await db_session.commit()
    return ladder


@pytest.fixture
def seed_rating(db_session: AsyncSession) -> Callable[[User, Model, int], Awaitable[None]]:
    async def seed(user: User, model: Model, elo: int) -> None:
        # Every cloud model shares the cloud ladder; `model` is kept for the callers' readability.
        ladder = await get_or_add_ladder(db_session, CLOUD_LADDER_SLUG, "cloud")
        db_session.add(Rating(user_id=user.id, ladder_id=ladder.id, elo=elo))
        await db_session.commit()

    return seed


@pytest.fixture
def log_in(client: AsyncClient) -> Callable[[User], None]:
    """Make `client` act as the given user (cookie auth is covered in test_auth_session)."""

    def log_in_as(user: User) -> None:
        app.dependency_overrides[get_current_user] = lambda: user

    return log_in_as


@pytest.fixture(autouse=True)
def isolated_result_outbox(tmp_path, monkeypatch):
    from app.services import result_outbox
    monkeypatch.setattr(result_outbox, "pending_results", result_outbox.ResultOutbox(tmp_path / "results"))

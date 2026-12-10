"""Topic lists: the pipe-delimited format shared by the CLI importer (`app/db/seed.py`) and the
admin upload route, and adding parsed topics without duplicating existing ones."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.engine.game_types import DEFAULT_GAME, get_game_type
from app.models.topic import Topic
from app.repositories.topic import TopicRepository
from app.schemas import AdminTopic, AdminTopicsPage, TopicUploadResult
from app.services.exceptions import TopicsInvalidError

ParsedTopic = tuple[str, str, str, str, str]

# One upload's limits (PROTOCOL.md). The example file has about 460 topics.
MAX_UPLOAD_TOPICS = 1000
RECENT_TOPICS_SHOWN = 50


def _valid_field(value: str) -> bool:
    return 1 <= len(value) <= 255


def parse_topics(text: str, source: str | None = None) -> list[ParsedTopic]:
    """Parse topic lines (`category | topic | pro | con` for Debate, `category | game | topic | pro | con`,
    or `category | game | topic` for non-Debate games). Blank lines and `#` comments are skipped."""
    topics: list[ParsedTopic] = []
    for line_number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        fields = [field.strip() for field in line.split("|")]
        where = f"{source}:{line_number}:" if source else f"Line {line_number}:"
        if len(fields) == 4 and all(_valid_field(field) for field in fields):
            topics.append((fields[0], DEFAULT_GAME, fields[1], fields[2], fields[3]))
            continue
        if len(fields) in (3, 5):
            try:
                game_type = get_game_type(fields[1])
            except ValueError as exc:
                raise ValueError(f"{where} unknown game '{fields[1]}'.") from exc
            if len(fields) == 3 and not game_type.has_positions and _valid_field(fields[0]) and _valid_field(fields[2]):
                topics.append((fields[0], game_type.name, fields[2], "", ""))
                continue
            if len(fields) == 5 and _valid_field(fields[0]) and _valid_field(fields[2]):
                pro, con = fields[3], fields[4]
                positions_ok = (
                    _valid_field(pro) and _valid_field(con)
                    if game_type.has_positions
                    else len(pro) <= 255 and len(con) <= 255
                )
                if positions_ok:
                    topics.append((fields[0], game_type.name, fields[2], pro, con))
                    continue
        raise ValueError(
            f"{where} expected category | topic | pro position | con position, "
            "category | game | topic | pro position | con position, or category | game | topic; "
            "each required field must contain 1–255 characters."
        )
    return topics


async def add_topics(session: AsyncSession, topics: list[ParsedTopic], *, is_active: bool) -> int:
    """Add topics not already stored (identical category/game/topic/positions), including duplicates
    within `topics`. Returns how many were added. The caller owns the transaction."""
    repository = TopicRepository(session)
    added = 0
    for category, game, topic, pro_position, con_position in dict.fromkeys(topics):
        if await repository.get_by_content(topic, pro_position, con_position, category, game=game):
            continue
        repository.add(Topic(
            category=category,
            game=game,
            topic=topic,
            pro_position=pro_position,
            con_position=con_position,
            is_active=is_active,
        ))
        added += 1
    await session.flush()
    return added


class TopicService:
    """Admin topic management. Callers have already checked the admin list (`AdminUserDependency`)."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def upload(self, text: str, *, is_active: bool) -> TopicUploadResult:
        try:
            topics = parse_topics(text)
        except ValueError as error:
            raise TopicsInvalidError(str(error)) from error
        if not topics:
            raise TopicsInvalidError("No topics found. Add one per line.")
        if len(topics) > MAX_UPLOAD_TOPICS:
            raise TopicsInvalidError(f"Upload at most {MAX_UPLOAD_TOPICS} topics at a time.")
        # Loading the admin already began the session's transaction (BACKEND.md), so end it here.
        try:
            added = await add_topics(self.session, topics, is_active=is_active)
            await self.session.commit()
        except BaseException:
            await self.session.rollback()
            raise
        return TopicUploadResult(added=added, skipped=len(topics) - added)

    async def recent(self) -> AdminTopicsPage:
        repository = TopicRepository(self.session)
        rows = await repository.list_recent(RECENT_TOPICS_SHOWN)
        return AdminTopicsPage(
            total=await repository.count(),
            topics=[AdminTopic.model_validate(row) for row in rows],
        )

from uuid import UUID

from sqlalchemy import case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.match import Match, MatchCategoryScore, MatchParticipant, MatchStatus, ScoreCategory, Side
from app.models.user import User


class UserRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_google_sub(self, google_sub: str) -> User | None:
        statement = select(User).where(User.google_sub == google_sub)
        result = await self.session.execute(statement)
        return result.scalar_one_or_none()

    async def get_by_tag(self, tag: str) -> User | None:
        statement = select(User).where(func.lower(User.tag) == tag.lower())
        result = await self.session.execute(statement)
        return result.scalar_one_or_none()
        
    async def get_by_uuid(self, user_id: UUID) -> User | None:
        statement = select(User).where(User.id == user_id)
        result = await self.session.execute(statement)
        return result.scalar_one_or_none()

    async def score_averages(self, user_id: UUID) -> tuple[int, dict[ScoreCategory, float]]:
        """Aggregate the player's side from complete scorecards across all arenas."""
        scored = (
            select(
                MatchCategoryScore.category,
                case((MatchParticipant.side == Side.PRO, MatchCategoryScore.pro_score),
                     else_=MatchCategoryScore.con_score).label("score"),
                func.count().over(partition_by=MatchCategoryScore.match_id).label("category_count"),
            )
            .select_from(MatchParticipant)
            .join(Match, Match.id == MatchParticipant.match_id)
            .join(MatchCategoryScore, MatchCategoryScore.match_id == Match.id)
            .where(MatchParticipant.user_id == user_id, Match.status == MatchStatus.COMPLETED,
                   Match.end_reason == "judged", Match.custom.is_(False))
            .subquery()
        )
        statement = (
            select(scored.c.category, func.count().label("match_count"), func.avg(scored.c.score))
            .where(scored.c.category_count == len(ScoreCategory))
            .group_by(scored.c.category)
        )
        rows = (await self.session.execute(statement)).all()
        if not rows:
            return 0, {}
        return rows[0].match_count, {category: float(average) for category, _, average in rows}

    async def search(self, query: str, limit: int, offset: int) -> list[User]:
        """Tagged users whose tag or username matches `query`, best first: exact tag, exact
        username, prefix, contains, then fuzzy. An exact tag wins because usernames aren't unique:
        anyone could take the name of the player being looked up."""
        tag = func.lower(User.tag)
        username = func.lower(User.username)
        needle = query.lower()
        contains = or_(tag.contains(needle, autoescape=True), username.contains(needle, autoescape=True))
        # `%>`: some part of the text is trigram-similar to the query (pg_trgm word similarity).
        fuzzy = or_(tag.op("%>")(needle), username.op("%>")(needle))
        statement = (
            select(User)
            .where(User.tag.is_not(None), or_(contains, fuzzy))
            .order_by(
                # `is_(True)`: a null username makes these NULL, which would sort first.
                (tag == needle).desc(),
                (username == needle).is_(True).desc(),
                or_(tag.startswith(needle, autoescape=True), username.startswith(needle, autoescape=True)).is_(True).desc(),
                contains.is_(True).desc(),
                func.greatest(func.word_similarity(needle, tag), func.word_similarity(needle, username)).desc(),
                func.length(User.tag),
                tag,
                User.id,
            )
            .limit(limit)
            .offset(offset)
        )
        result = await self.session.execute(statement)
        return list(result.scalars())

    async def set_tag_if_unset(self, user_id: UUID, tag: str) -> User | None:
        """Atomically set a tag only if none exists; returns None if one already did."""
        statement = (
            update(User)
            .where(User.id == user_id, User.tag.is_(None))
            .values(tag=tag)
            .returning(User)
        )
        result = await self.session.execute(statement)
        return result.scalar_one_or_none()

    def add(self, user: User) -> None:
        self.session.add(user)

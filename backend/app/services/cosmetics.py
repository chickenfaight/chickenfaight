"""Titles and avatar frames: listing what a player owns and equipping one (app/services/leagues.py)."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User, UserCosmetic
from app.schemas.schemas import CosmeticRead, CosmeticsRead, CosmeticsUpdate
from app.services.exceptions import CosmeticNotOwnedError
from app.services.leagues import CATALOGUE, COSMETICS, STARTER_IDS


async def owned_ids(session: AsyncSession, user_id) -> set[str]:
    unlocked = await session.scalars(select(UserCosmetic.cosmetic_id).where(UserCosmetic.user_id == user_id))
    return set(STARTER_IDS) | set(unlocked)


async def list_cosmetics(session: AsyncSession, user: User) -> CosmeticsRead:
    owned = await owned_ids(session, user.id)
    return CosmeticsRead(
        items=[CosmeticRead(id=item.id, kind=item.kind, name=item.name, tier=item.tier, ladder=item.ladder,
                            owned=item.id in owned) for item in CATALOGUE],
        title=user.title_id, frame=user.frame_id,
    )


async def equip(session: AsyncSession, user: User, body: CosmeticsUpdate) -> CosmeticsRead:
    owned = await owned_ids(session, user.id)
    for kind in ("title", "frame"):
        if kind not in body.model_fields_set:
            continue
        chosen = getattr(body, kind)
        if chosen is not None:
            item = COSMETICS.get(chosen)
            if item is None or item.kind != kind or chosen not in owned:
                raise CosmeticNotOwnedError()
        setattr(user, f"{kind}_id", chosen)
    await session.commit()
    return await list_cosmetics(session, user)

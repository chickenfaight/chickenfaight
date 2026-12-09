"""Provision the two ladders (US9): every cloud model shares `cloud-arena`; BILC devices and saved
endpoints share `byom-arena`. The migration creates both; this restores a missing one."""
import asyncio
import sys

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Ladder
from app.models.ladder_rating import BYOM_LADDER_SLUG, CLOUD_LADDER_SLUG

LADDERS = (
    {"slug": CLOUD_LADDER_SLUG, "display_name": "Cloud models", "kind": "cloud",
     "provider_metadata": {"provider": "cloud"}},
    {"slug": BYOM_LADDER_SLUG, "display_name": "BYOM / BYOK", "kind": "byom",
     "provider_metadata": {"provider": "byom", "context_length": 4096}},
)


async def provision_ladders(session: AsyncSession) -> int:
    """Add any missing ladder in one transaction using a fresh session; returns how many."""
    added = 0
    async with session.begin():
        existing = set(await session.scalars(select(Ladder.slug)))
        for ladder in LADDERS:
            if ladder["slug"] not in existing:
                session.add(Ladder(is_active=True, **ladder))
                added += 1
    return added


async def main() -> None:
    from app.db.session import SessionFactory, engine

    try:
        async with SessionFactory() as session:
            added = await provision_ladders(session)
        print(f"Added {added} ladder(s). Existing ladders were left unchanged.")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())

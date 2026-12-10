"""Operator-configured administrator grants, bound to account IDs."""

from uuid import UUID

from app.config import settings


def is_admin_user(user_id: UUID) -> bool:
    return user_id in settings.admin_user_ids

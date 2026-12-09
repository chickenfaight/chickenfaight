"""Who may use the admin routes (PROTOCOL.md, "REST — admin").

The allowlist is the `ADMIN_TAGS` environment variable (`settings.admin_tags`), so granting admin
takes access to the server's configuration, never a request. Tags never change once set
(BACKEND.md, "Tags and usernames"), so a tag names one account for good. Compared ignoring case,
like tag uniqueness.
"""

from app.config import settings


def is_admin_tag(tag: str | None) -> bool:
    return tag is not None and tag.lower() in settings.admin_tags

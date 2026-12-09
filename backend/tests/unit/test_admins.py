from dataclasses import replace

import pytest

from app.auth import admins
from app.config import admin_tags, settings


def test_admin_tags_parse_comma_separated_lowercase():
    assert admin_tags("Gamin_John, other_admin ,,") == frozenset({"gamin_john", "other_admin"})
    assert admin_tags(None) == frozenset()
    assert admin_tags("") == frozenset()


@pytest.mark.parametrize("value", ["ab", "has space", "bad-tag", "x" * 25])
def test_admin_tags_reject_malformed_entries(value):
    # A malformed entry could never match an account, so it would silently grant nobody.
    with pytest.raises(RuntimeError, match="ADMIN_TAGS"):
        admin_tags(value)


def test_is_admin_tag_ignores_case_and_rejects_untagged(monkeypatch):
    monkeypatch.setattr(admins, "settings", replace(settings, admin_tags=admin_tags("Some_Admin")))
    assert admins.is_admin_tag("SOME_ADMIN") and admins.is_admin_tag("some_admin")
    assert not admins.is_admin_tag("someone_else")
    assert not admins.is_admin_tag(None)
    assert not admins.is_admin_tag("")

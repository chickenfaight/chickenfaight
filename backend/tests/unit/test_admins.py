from dataclasses import replace
from uuid import uuid4

import pytest

from app.auth import admins
from app.config import parse_admin_user_ids


@pytest.mark.parametrize("value", [None, "", " "])
def test_empty_admin_configuration_grants_nobody(value, monkeypatch):
    monkeypatch.setattr(admins, "settings", replace(admins.settings, admin_user_ids=parse_admin_user_ids(value)))
    assert not admins.is_admin_user(uuid4())


def test_admin_grants_match_only_configured_account_ids(monkeypatch):
    first, second = uuid4(), uuid4()
    ids = parse_admin_user_ids(f" {first}, {str(second).upper()}, {first} ")
    monkeypatch.setattr(admins, "settings", replace(admins.settings, admin_user_ids=ids))
    assert ids == {first, second}
    assert admins.is_admin_user(first)
    assert admins.is_admin_user(second)
    assert not admins.is_admin_user(uuid4())


def test_invalid_admin_configuration_fails_at_startup():
    with pytest.raises(RuntimeError, match="ADMIN_USER_IDS"):
        parse_admin_user_ids(f"{uuid4()}, not-a-uuid")

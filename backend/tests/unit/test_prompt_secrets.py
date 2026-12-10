from dataclasses import replace
from uuid import uuid4

import pytest

from app.services import prompt_secrets
from app.services.prompt_secrets import PromptSecretError


def test_round_trip_and_binding_to_challenge_and_author():
    challenge, author = uuid4(), uuid4()
    blob = prompt_secrets.encrypt("Argue from history.", challenge_id=challenge, user_id=author)
    assert b"history" not in blob
    assert prompt_secrets.decrypt(blob, challenge_id=challenge, user_id=author) == "Argue from history."
    # Moved to another challenge or author, it no longer decrypts.
    with pytest.raises(PromptSecretError):
        prompt_secrets.decrypt(blob, challenge_id=uuid4(), user_id=author)
    with pytest.raises(PromptSecretError):
        prompt_secrets.decrypt(blob, challenge_id=challenge, user_id=uuid4())


def test_tampering_and_unknown_formats_fail():
    challenge, author = uuid4(), uuid4()
    blob = bytearray(prompt_secrets.encrypt("Plan.", challenge_id=challenge, user_id=author))
    blob[-1] ^= 1
    with pytest.raises(PromptSecretError):
        prompt_secrets.decrypt(bytes(blob), challenge_id=challenge, user_id=author)
    with pytest.raises(PromptSecretError):
        prompt_secrets.decrypt(b"\x09short", challenge_id=challenge, user_id=author)


def test_a_new_session_secret_makes_old_prompts_unreadable(monkeypatch):
    challenge, author = uuid4(), uuid4()
    blob = prompt_secrets.encrypt("Plan.", challenge_id=challenge, user_id=author)
    monkeypatch.setattr(prompt_secrets, "settings", replace(prompt_secrets.settings, session_secret="a different secret"))
    with pytest.raises(PromptSecretError):
        prompt_secrets.decrypt(blob, challenge_id=challenge, user_id=author)

"""Encryption for the one player prompt the server stores: an asynchronous challenge's, until its match
is recorded or it expires (PROTOCOL.md, "Asynchronous challenges").

AES-256-GCM with a random 96-bit nonce, as for saved API keys (`endpoint_secrets.py`), under a key
derived from `SESSION_SECRET` with HKDF, so it needs no configuration of its own. The ciphertext is bound
to its challenge and author (associated data). Challenges live at most 12 hours, so rotating
`SESSION_SECRET` only costs the ones waiting at the time. Layout: version (1 byte) | nonce (12 bytes) |
ciphertext and tag."""

import os
from functools import cache
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.config import settings

VERSION = 1
NONCE_BYTES = 12


class PromptSecretError(Exception):
    """A stored prompt can't be decrypted: the secret changed, or the data was altered."""


@cache
def _key(secret: str) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                info=b"chickenfaight async challenge prompts").derive(secret.encode())


def _associated_data(challenge_id: UUID, user_id: UUID) -> bytes:
    return f"async_challenges:{challenge_id}:{user_id}".encode()


def encrypt(prompt: str, *, challenge_id: UUID, user_id: UUID) -> bytes:
    nonce = os.urandom(NONCE_BYTES)
    sealed = AESGCM(_key(settings.session_secret)).encrypt(nonce, prompt.encode(), _associated_data(challenge_id, user_id))
    return bytes([VERSION]) + nonce + sealed


def decrypt(blob: bytes, *, challenge_id: UUID, user_id: UUID) -> str:
    header = 1 + NONCE_BYTES
    if len(blob) <= header or blob[0] != VERSION:
        raise PromptSecretError("Unknown prompt format")
    try:
        return AESGCM(_key(settings.session_secret)).decrypt(
            blob[1:header], blob[header:], _associated_data(challenge_id, user_id)).decode()
    except (InvalidTag, UnicodeDecodeError) as exc:
        raise PromptSecretError("The stored prompt failed its integrity check") from exc

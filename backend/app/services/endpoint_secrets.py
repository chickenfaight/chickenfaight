"""Encryption for the API keys players save with their own endpoints (BYOK).

AES-256-GCM with a random 96-bit nonce per encryption. The ciphertext is bound to its row (endpoint ID
and owner as associated data), so a ciphertext copied into another row, or another player's, fails to
decrypt. Layout: version (1 byte) | key ID (4 bytes) | nonce (12 bytes) | ciphertext and tag.
Keys come from `BYOK_ENCRYPTION_KEYS`: the first encrypts, every one decrypts (rotation)."""

import hashlib
import os
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.config import settings

VERSION = 1
NONCE_BYTES = 12
KEY_ID_BYTES = 4


class EndpointSecretError(Exception):
    """A saved key can't be decrypted: its encryption key is gone, or the data was altered."""


def keys() -> tuple[bytes, ...]:
    return settings.byok_encryption_keys


def available() -> bool:
    return bool(keys())


def _key_id(key: bytes) -> bytes:
    return hashlib.sha256(b"chickenfaight byok key id\x00" + key).digest()[:KEY_ID_BYTES]


def _associated_data(endpoint_id: UUID, user_id: UUID) -> bytes:
    return f"model_endpoints:{endpoint_id}:{user_id}".encode()


def encrypt(api_key: str, *, endpoint_id: UUID, user_id: UUID) -> bytes:
    current = keys()
    if not current:
        raise EndpointSecretError("No encryption key is configured")
    key = current[0]
    nonce = os.urandom(NONCE_BYTES)
    sealed = AESGCM(key).encrypt(nonce, api_key.encode(), _associated_data(endpoint_id, user_id))
    return bytes([VERSION]) + _key_id(key) + nonce + sealed


def decrypt(blob: bytes, *, endpoint_id: UUID, user_id: UUID) -> str:
    header = 1 + KEY_ID_BYTES + NONCE_BYTES
    if len(blob) <= header or blob[0] != VERSION:
        raise EndpointSecretError("Unknown key format")
    key_id, nonce, sealed = blob[1:1 + KEY_ID_BYTES], blob[1 + KEY_ID_BYTES:header], blob[header:]
    key = next((key for key in keys() if _key_id(key) == key_id), None)
    if key is None:
        raise EndpointSecretError("The key was encrypted with a key that is no longer configured")
    try:
        return AESGCM(key).decrypt(nonce, sealed, _associated_data(endpoint_id, user_id)).decode()
    except (InvalidTag, UnicodeDecodeError) as exc:
        raise EndpointSecretError("The saved key failed its integrity check") from exc

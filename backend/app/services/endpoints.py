"""Players' saved OpenAI-compatible endpoints for the BYOM arena (BYOK, US15).

Each endpoint belongs to one player: every method takes the caller and treats another player's
endpoint as missing (404). API keys are encrypted at rest (`endpoint_secrets.py`), never returned, and
decrypted only to make a request. Changing the URL of an endpoint with a saved key requires entering the
key again, so a hijacked session can't redirect a saved key to a server of its choosing."""

import ipaddress
import unicodedata
from datetime import UTC, datetime
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.inference.endpoint_client import CheckResult, EndpointConfig, check_endpoint, is_public_address
from app.models import ModelEndpoint, User
from app.schemas.bilc import apply_chicken
from app.schemas.schemas import EndpointCreate, EndpointUpdate
from app.services import endpoint_secrets
from app.services.exceptions import (
    ByokUnavailableError,
    EndpointInvalidError,
    EndpointKeyRequiredError,
    EndpointLimitError,
    EndpointNotFoundError,
)

MAX_ENDPOINTS = 10
MAX_NAME = 64
MAX_URL = 512
MAX_MODEL = 200
MAX_KEY = 512


def _has_hidden_characters(text: str) -> bool:
    return any(unicodedata.category(ch) in ("Cc", "Cf") for ch in text)


def validate_name(name: str) -> str:
    name = name.strip()
    if not 1 <= len(name) <= MAX_NAME or _has_hidden_characters(name):
        raise EndpointInvalidError(f"Give the endpoint a name of 1 to {MAX_NAME} characters.")
    return name


def validate_model(model: str) -> str:
    model = model.strip()
    if not 1 <= len(model) <= MAX_MODEL or _has_hidden_characters(model) or any(ch.isspace() for ch in model):
        raise EndpointInvalidError(f"Enter the model's exact ID, up to {MAX_MODEL} characters with no spaces.")
    return model


def validate_key(key: str | None) -> str | None:
    if key is None:
        return None
    key = key.strip()
    if not key:
        return None
    if len(key) > MAX_KEY or _has_hidden_characters(key) or any(ch.isspace() for ch in key):
        raise EndpointInvalidError("That API key has spaces or characters a key can't contain.")
    return key


def validate_base_url(url: str) -> str:
    """An OpenAI-compatible base URL such as https://api.example.com/v1, normalized without a trailing
    slash. Public HTTPS only, unless `BYOK_ALLOW_PRIVATE_NETWORKS` is on for development. Hosts are
    checked again when connecting, since a name can resolve differently later."""
    url = url.strip()
    allow_private = settings.byok_allow_private_networks
    try:
        parts = urlsplit(url)
        port = parts.port  # raises for a malformed port
    except ValueError as exc:
        raise EndpointInvalidError("That isn't a valid URL.") from exc
    if len(url) > MAX_URL or _has_hidden_characters(url):
        raise EndpointInvalidError(f"Use a URL of up to {MAX_URL} characters.")
    if parts.scheme != "https" and not (allow_private and parts.scheme == "http"):
        raise EndpointInvalidError("Use an https:// URL, so your API key is encrypted on the way.")
    host = parts.hostname
    if not host:
        raise EndpointInvalidError("The URL needs a host, like https://api.example.com/v1.")
    if parts.username is not None or parts.password is not None:
        raise EndpointInvalidError("Put the API key in its own field, not in the URL.")
    if parts.query or parts.fragment:
        raise EndpointInvalidError("Use the base URL only, without ? or # parts.")
    if not allow_private:
        try:
            literal = ipaddress.ip_address(host)
        except ValueError:
            literal = None
        if (literal is not None and not is_public_address(host)) or host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
            raise EndpointInvalidError("That address is private or local, so the server can't use it. Use a public HTTPS URL.")
    netloc = parts.hostname if port is None else f"{parts.hostname}:{port}"
    if ":" in parts.hostname:  # IPv6 literal
        netloc = f"[{parts.hostname}]" if port is None else f"[{parts.hostname}]:{port}"
    return urlunsplit((parts.scheme, netloc, parts.path.rstrip("/"), "", ""))


class EndpointService:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def list(self, user: User) -> list[ModelEndpoint]:
        return list(await self.session.scalars(
            select(ModelEndpoint).where(ModelEndpoint.user_id == user.id).order_by(ModelEndpoint.created_at, ModelEndpoint.id)
        ))

    async def get_owned(self, user: User, endpoint_id: UUID) -> ModelEndpoint:
        endpoint = await self.session.get(ModelEndpoint, endpoint_id)
        if endpoint is None or endpoint.user_id != user.id:
            raise EndpointNotFoundError()
        return endpoint

    async def create(self, user: User, body: EndpointCreate) -> ModelEndpoint:
        name, base_url, model = validate_name(body.name), validate_base_url(body.base_url), validate_model(body.model)
        key = validate_key(body.api_key)
        if key is not None and not endpoint_secrets.available():
            raise ByokUnavailableError()
        count = await self.session.scalar(select(func.count()).where(ModelEndpoint.user_id == user.id))
        if count >= MAX_ENDPOINTS:
            raise EndpointLimitError()
        endpoint = ModelEndpoint(id=uuid4(), user_id=user.id, name=name, base_url=base_url, model=model)
        if key is not None:
            endpoint.api_key_encrypted = endpoint_secrets.encrypt(key, endpoint_id=endpoint.id, user_id=user.id)
        self.session.add(endpoint)
        await self.session.commit()
        await self.session.refresh(endpoint)
        return endpoint

    async def update(self, user: User, endpoint_id: UUID, body: EndpointUpdate) -> ModelEndpoint:
        endpoint = await self.get_owned(user, endpoint_id)
        fields = body.model_fields_set
        if "name" in fields:
            endpoint.name = validate_name(body.name)
        if "model" in fields:
            endpoint.model = validate_model(body.model)
        key = validate_key(body.api_key) if "api_key" in fields else None
        if "base_url" in fields:
            base_url = validate_base_url(body.base_url)
            if base_url != endpoint.base_url and endpoint.api_key_encrypted is not None and key is None and "api_key" not in fields:
                raise EndpointKeyRequiredError()
            endpoint.base_url = base_url
        if "api_key" in fields:
            if key is None:
                endpoint.api_key_encrypted = None
            else:
                if not endpoint_secrets.available():
                    raise ByokUnavailableError()
                endpoint.api_key_encrypted = endpoint_secrets.encrypt(key, endpoint_id=endpoint.id, user_id=user.id)
        if body.chicken is not None:
            apply_chicken(endpoint, body.chicken)
        # A changed endpoint hasn't been checked yet; a new chicken changes nothing it calls.
        if fields - {"chicken"}:
            endpoint.last_tested_at = endpoint.last_test_ok = None
        await self.session.commit()
        await self.session.refresh(endpoint)
        return endpoint

    async def delete(self, user: User, endpoint_id: UUID) -> None:
        endpoint = await self.get_owned(user, endpoint_id)
        await self.session.delete(endpoint)
        await self.session.commit()

    async def check(self, user: User, endpoint_id: UUID) -> CheckResult:
        endpoint = await self.get_owned(user, endpoint_id)
        config = config_of(endpoint)
        # Don't hold the database session through a call that can take 20 seconds.
        await self.session.commit()
        result = await check_endpoint(config)
        endpoint.last_tested_at, endpoint.last_test_ok = datetime.now(UTC), result.ok
        await self.session.commit()
        return result


def config_of(endpoint: ModelEndpoint) -> EndpointConfig:
    """The endpoint with its key decrypted, for one request or match; never stored or logged."""
    key = None
    if endpoint.api_key_encrypted is not None:
        if not endpoint_secrets.available():
            raise ByokUnavailableError()
        try:
            key = endpoint_secrets.decrypt(endpoint.api_key_encrypted, endpoint_id=endpoint.id, user_id=endpoint.user_id)
        except endpoint_secrets.EndpointSecretError as exc:
            raise EndpointInvalidError("The saved API key can't be read anymore. Enter it again.") from exc
    return EndpointConfig(endpoint.name, endpoint.base_url, endpoint.model, key)


async def load_config(session: AsyncSession, user_id: UUID, endpoint_id: UUID) -> EndpointConfig | None:
    """For the engine: the player's endpoint, or None if it's gone or unreadable."""
    endpoint = await session.get(ModelEndpoint, endpoint_id)
    if endpoint is None or endpoint.user_id != user_id:
        return None
    try:
        return config_of(endpoint)
    except (ByokUnavailableError, EndpointInvalidError):
        return None

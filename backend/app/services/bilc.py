"""Pairing and authenticating BILC devices (PROTOCOL.md, "REST — BILC"; BILC.md, "Pairing and auth flow").

Pairing codes and refresh tokens are random strings from `secrets`; only their SHA-256 hashes are stored.
"""

import hmac
import secrets
import string
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.bilc import BilcIdentity, issue_access_token
from app.models.bilc import BilcDevice, BilcDeviceModel, BilcPairingCode, BilcSpentRefreshToken
from app.models.user import User
from app.repositories.bilc import BilcRepository
from app.schemas import (
    BilcDeviceRead, BilcModelRead, BilcModelUpdate, BilcRegister, BilcRegistered, BilcTokens,
    Chicken, Hello, PairingCodeRead,
)
from app.schemas.bilc import apply_chicken
from app.services.auth_session import hash_token
from app.services.bilc_rules import size_class
from app.services.exceptions import (
    BilcDeviceNotFoundError,
    BilcModelNotFoundError,
    PairingCodeInvalidError,
    TokenInvalidError,
    TokenReusedError,
)

PAIRING_CODE_LIFETIME = timedelta(minutes=10)
REFRESH_TOKEN_LIFETIME = timedelta(days=30)
PAIRING_CODE_LENGTH = 8
PAIRING_CODE_ALPHABET = string.ascii_uppercase + "23456789"


def new_refresh_token() -> str:
    return secrets.token_urlsafe(32)


class BilcService:
    """Device pairing, token rotation, and the owner's device list.

    Web routes use `CurrentUserDependency`, whose user lookup already began the transaction, so they
    finish with `commit()`; BILC's own routes have no user and open one with `begin()`.
    """

    def __init__(self, session: AsyncSession):
        self.session = session
        self.devices = BilcRepository(session)

    async def create_pairing_code(self, user: User) -> PairingCodeRead:
        now = datetime.now(timezone.utc)
        code = "".join(secrets.choice(PAIRING_CODE_ALPHABET) for _ in range(PAIRING_CODE_LENGTH))
        expires_at = now + PAIRING_CODE_LIFETIME
        await self.devices.delete_stale_codes(user.id, now)
        self.devices.add(BilcPairingCode(code_hash=hash_token(code), user_id=user.id, expires_at=expires_at))
        await self.session.commit()
        return PairingCodeRead(code=code, expires_at=expires_at)

    async def register(self, data: BilcRegister) -> BilcRegistered:
        now = datetime.now(timezone.utc)
        refresh_token = new_refresh_token()
        async with self.session.begin():
            user_id = await self.devices.use_pairing_code(hash_token(data.pairing_code), now)
            if user_id is None:
                raise PairingCodeInvalidError()
            device = BilcDevice(
                user_id=user_id,
                name=data.device_name,
                platform=data.platform,
                client_version=data.client_version,
                refresh_token_hash=hash_token(refresh_token),
                refresh_token_expires_at=now + REFRESH_TOKEN_LIFETIME,
                last_seen_at=now,
            )
            self.devices.add(device)
            await self.session.flush()
            device_id = device.id
        return BilcRegistered(bilc_id=device_id, refresh_token=refresh_token)

    async def refresh(self, device_id: UUID, refresh_token: str) -> BilcTokens:
        """Exchange a refresh token for an access token and a new refresh token.

        Each refresh token works once. Reuse before its original expiry revokes the device,
        which must be paired again.
        """
        presented = hash_token(refresh_token)
        new_token = new_refresh_token()
        async with self.session.begin():
            device = await self.devices.get_for_update(device_id)
            if device is None or device.revoked_at is not None or device.refresh_token_hash is None:
                raise TokenInvalidError()
            now = datetime.now(timezone.utc)
            if hmac.compare_digest(presented, device.refresh_token_hash):
                expires_at = device.refresh_token_expires_at
                if expires_at is None or expires_at <= now:
                    # Unused for 30 days: pair again.
                    raise TokenInvalidError()
                await self.devices.delete_spent_tokens(device.id, expired_by=now)
                self.devices.add(BilcSpentRefreshToken(
                    device_id=device.id,
                    token_hash=device.refresh_token_hash,
                    expires_at=expires_at,
                ))
                device.refresh_token_hash = hash_token(new_token)
                device.refresh_token_expires_at = now + REFRESH_TOKEN_LIFETIME
                device.last_seen_at = now
                identity = BilcIdentity(device_id=device.id, user_id=device.user_id)
            elif await self.devices.is_spent_token(device.id, presented, now):
                await self._revoke(device, now)
                identity = None
            else:
                raise TokenInvalidError()
        if identity is None:
            # Raised after the block, so the revocation is committed rather than rolled back.
            raise TokenReusedError(device_id)
        access_token, expires_at = issue_access_token(identity, now)
        return BilcTokens(access_token=access_token, expires_at=expires_at, refresh_token=new_token)

    async def list_devices(
        self,
        user: User,
        status: Callable[[UUID], str],
        live_hello: Callable[[UUID], Hello | None],
    ) -> list[BilcDeviceRead]:
        """The caller's devices, with each one's live offline/idle/busy state and offered models. Size
        classes come from the current connection if there is one, else from what was last reported."""
        devices = await self.devices.list_active(user.id)
        models = await self.devices.list_models([device.id for device in devices])
        await self.session.commit()
        reads = []
        for device in devices:
            hello = live_hello(device.id)
            default = hello.model.name if hello else (device.model_metadata or {}).get("name")
            own = sorted((m for m in models if m.device_id == device.id), key=lambda m: m.local_name != default)
            reads.append(BilcDeviceRead(
                id=device.id,
                name=device.name,
                platform=device.platform,
                client_version=device.client_version,
                model_name=(device.model_metadata or {}).get("name"),
                models=[model_read(m, hello) for m in own],
                size_class=(size_class(hello.model.model_dump()) if hello
                            else size_class(device.model_metadata) if device.model_metadata else None),
                online=status(device.id) != "offline",
                status=status(device.id),
                last_seen_at=device.last_seen_at,
                created_at=device.created_at,
            ))
        return reads

    async def get_owned_model(self, user: User, model_id: UUID) -> tuple[BilcDevice, BilcDeviceModel]:
        """One of the caller's device models, with its unrevoked device; anyone else's looks missing."""
        model = await self.devices.get_model(model_id)
        device = await self.devices.get(model.device_id) if model is not None else None
        if model is None or device is None or device.user_id != user.id or device.revoked_at is not None:
            raise BilcModelNotFoundError()
        return device, model

    async def update_model(self, user: User, model_id: UUID, body: BilcModelUpdate, live_hello: Callable[[UUID], Hello | None]) -> BilcModelRead:
        device, model = await self.get_owned_model(user, model_id)
        if "name" in body.model_fields_set:
            model.display_name = body.name
        if body.chicken is not None:
            apply_chicken(model, body.chicken)
        await self.session.commit()
        return model_read(model, live_hello(device.id))

    async def remove_model(self, user: User, model_id: UUID, withdraw: Callable[[UUID, str], Awaitable[bool]]) -> None:
        """Stop the device offering one of its models (PROTOCOL.md, "Chickens"): off every list now,
        and `withdraw` tells the device if it's connected; otherwise it's told after its next HELLO."""
        device, model = await self.get_owned_model(user, model_id)
        model.offered, model.remove_pending = False, True
        await self.session.commit()
        if await withdraw(device.id, model.local_name):
            model.remove_pending = False
            await self.session.commit()

    async def get_owned(self, user: User, device_id: UUID) -> BilcDevice:
        """The caller's unrevoked device; anyone else's looks missing."""
        device = await self.devices.get(device_id)
        if device is None or device.user_id != user.id or device.revoked_at is not None:
            raise BilcDeviceNotFoundError()
        return device

    async def revoke(self, user: User, device_id: UUID) -> None:
        device = await self.devices.get_for_update(device_id)
        # Someone else's device looks the same as a missing one.
        if device is None or device.user_id != user.id or device.revoked_at is not None:
            await self.session.rollback()
            raise BilcDeviceNotFoundError()
        await self._revoke(device, datetime.now(timezone.utc))
        await self.session.commit()

    async def _revoke(self, device: BilcDevice, now: datetime) -> None:
        device.revoked_at = now
        device.refresh_token_hash = None
        device.refresh_token_expires_at = None
        await self.devices.delete_spent_tokens(device.id)

    async def record_hello(self, identity: BilcIdentity, hello: Hello) -> list[str] | None:
        """Record HELLO only while the device is still active and owned by this identity; None if it
        isn't. Returns the offered models removed on the website meanwhile, for `MODEL_REMOVE`."""
        removed: list[str] = []
        async with self.session.begin():
            device = await self.devices.get_for_update(identity.device_id)
            if device is None or device.revoked_at is not None or device.user_id != identity.user_id:
                return None
            device.client_version = hello.client_version
            device.platform = hello.platform
            device.model_metadata = hello.model.model_dump()
            device.last_seen_at = datetime.now(timezone.utc)
            offered = {model.name: model.model_dump() for model in hello.offered()}
            for row in await self.devices.list_models([device.id], offered_only=False):
                if row.remove_pending and row.local_name in offered:
                    del offered[row.local_name]
                    removed.append(row.local_name)
                row.remove_pending = False
                row.offered = row.local_name in offered
                if row.offered:
                    row.model_metadata = offered.pop(row.local_name)
            for name, metadata in offered.items():
                self.devices.add(BilcDeviceModel(device_id=device.id, local_name=name, model_metadata=metadata))
        return removed


def model_read(model: BilcDeviceModel, hello: Hello | None) -> BilcModelRead:
    live = hello.offered_model(model.local_name) if hello else None
    return BilcModelRead(
        id=model.id, name=model.display_name or model.local_name, local_name=model.local_name,
        chicken=Chicken.of(model),
        size_class=size_class(live.model_dump() if live else model.model_metadata),
    )

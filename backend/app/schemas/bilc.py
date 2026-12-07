"""BILC REST bodies and WebSocket payloads (PROTOCOL.md, "REST — BILC" and "WebSocket — BILC")."""

import json
import unicodedata
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

# BACKEND.md, "JSONB conventions": client-supplied model metadata is capped at 4 KB.
MAX_MODEL_METADATA_BYTES = 4096
# The most local models one device can offer.
MAX_DEVICE_MODELS = 16


def visible_text(value: str) -> str:
    """Trimmed text without control or invisible formatting characters, which could spoof or hide names."""
    value = value.strip()
    if not value or any(unicodedata.category(ch) in ("Cc", "Cf") for ch in value):
        raise ValueError("must be visible text")
    return value


VisibleText = Annotated[str, AfterValidator(visible_text)]


ChickenColor = Literal["sunny", "snow", "cocoa", "ember", "mint", "sky", "lilac", "night"]
ChickenShape = Literal["round", "tall", "chonk", "tiny"]
ChickenHat = Literal["none", "top", "cap", "crown", "party", "cowboy", "beanie", "flower"]


class Chicken(BaseModel):
    """A model's little chicken (PROTOCOL.md, "Chickens"); the values match app/models/chicken.py."""
    color: ChickenColor
    shape: ChickenShape
    hat: ChickenHat

    @classmethod
    def of(cls, row: Any) -> "Chicken":
        return cls(color=row.chicken_color, shape=row.chicken_shape, hat=row.chicken_hat)


def apply_chicken(row: Any, chicken: Chicken) -> None:
    row.chicken_color, row.chicken_shape, row.chicken_hat = chicken.color, chicken.shape, chicken.hat


class PairingCodeRead(BaseModel):
    code: str
    expires_at: datetime


class BilcRegister(BaseModel):
    pairing_code: str = Field(max_length=16)
    device_name: VisibleText = Field(max_length=64)
    platform: VisibleText = Field(max_length=32)
    client_version: VisibleText = Field(max_length=32)

    @field_validator("pairing_code")
    @classmethod
    def normalize_code(cls, code: str) -> str:
        # Typed by hand, so accept lowercase and the grouping the web app shows (ABCD-EFGH).
        return code.strip().replace("-", "").replace(" ", "").upper()


class BilcRegistered(BaseModel):
    bilc_id: UUID
    refresh_token: str


class BilcTokenRequest(BaseModel):
    bilc_id: UUID
    refresh_token: str = Field(max_length=128)


class BilcTokens(BaseModel):
    access_token: str
    expires_at: datetime
    refresh_token: str


class BilcModelRead(BaseModel):
    """One model a device offers. `name` is the player's name for it, else `local_name`."""
    id: UUID
    name: str
    local_name: str
    chicken: Chicken
    size_class: Literal["small", "medium", "large"]
    hidden: bool  # removed by its owner: shown only on the devices page, to restore


class BilcDeviceRead(BaseModel):
    id: UUID
    name: str
    platform: str
    client_version: str
    model_name: str | None
    # The models it offered in its last HELLO, default first.
    models: list[BilcModelRead] = []
    # Parameter-count class from the model's reported size (PROTOCOL.md, "BYOM arena"); null until it connects.
    size_class: Literal["small", "medium", "large"] | None
    online: bool
    status: Literal["offline", "idle", "busy"]
    last_seen_at: datetime | None
    created_at: datetime


class BilcModelUpdate(BaseModel):
    """Omitted fields are unchanged; `name: null` goes back to the model's own name, and `hidden`
    removes the model from the profile and Play (true) or restores it (false)."""
    name: VisibleText | None = Field(default=None, max_length=64)
    chicken: Chicken | None = None
    hidden: bool | None = None


class BilcReleaseAsset(BaseModel):
    platform: Literal["mac", "win", "linux"]
    arch: Literal["amd64", "arm64"]
    url: str
    sha256: str


class BilcRelease(BaseModel):
    version: str | None  # null until a release is published or if GitHub has never answered
    min_supported_version: str
    protocol_version: int
    assets: list[BilcReleaseAsset]


class HelloModel(BaseModel):
    name: VisibleText = Field(max_length=128)
    context_length: int | None = Field(default=None, ge=1)
    metadata: dict[str, Any] = {}


class Hello(BaseModel):
    """First frame on the BILC socket. Unknown fields are ignored, per PROTOCOL.md's conventions."""
    model_config = ConfigDict(extra="ignore")

    protocol_version: int
    client_version: VisibleText = Field(max_length=32)
    platform: VisibleText = Field(max_length=32)
    model: HelloModel
    # Every model the device offers, default first; older clients send only `model`.
    models: list[HelloModel] = Field(default=[], max_length=MAX_DEVICE_MODELS)

    @field_validator("model")
    @classmethod
    def cap_model_size(cls, model: HelloModel) -> HelloModel:
        if len(json.dumps(model.model_dump()).encode()) > MAX_MODEL_METADATA_BYTES:
            raise ValueError("model information is over 4 KB")
        return model

    @field_validator("models")
    @classmethod
    def cap_models_size(cls, models: list[HelloModel]) -> list[HelloModel]:
        for model in models:
            cls.cap_model_size(model)
        return models

    def offered(self) -> list[HelloModel]:
        """The models this device plays with: `model` first, then the rest of `models`, by name once."""
        seen: dict[str, HelloModel] = {}
        for model in [self.model, *self.models]:
            seen.setdefault(model.name, model)
        return list(seen.values())

    def offered_model(self, name: str | None) -> HelloModel | None:
        """An offered model by name, or the default for None; None if it isn't offered."""
        if name is None:
            return self.model
        return next((model for model in self.offered() if model.name == name), None)

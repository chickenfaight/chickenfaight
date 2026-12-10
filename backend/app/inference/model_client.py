from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
import json
from typing import Literal, Protocol, TypedDict
from urllib.parse import urlparse
from uuid import UUID

from openai import AsyncOpenAI

from app.config import settings
from app.engine.game_types import BaseGameType, DebateGame
from app.models import Topic
from app.schemas import Verdict
from app.schemas.verdict import JudgeResponse

# Preserved for callers and tests referencing the default Debate judge instructions.
JUDGE_PROMPT = DebateGame.judge_prompt


class Message(TypedDict):
    role: Literal["system", "user", "assistant"]
    content: str


class ModelClient(ABC):
    @abstractmethod
    def stream(self, messages: list[Message], max_tokens: int = 200, phase: str = "opening") -> AsyncIterator[str]:
        ...


class OpenAIModelClient(ModelClient):
    """The server's own provider by default. A player's saved endpoint (BYOK) passes its own URL, key,
    and a client that can only reach public addresses (`endpoint_client.py`)."""

    def __init__(self, model: str, *, base_url: str | None = None, api_key: str | None = None,
                 http_client=None, max_retries: int = 2, game_type: BaseGameType | None = None):
        self.model = model
        base_url = base_url or settings.inference_base_url
        self.openrouter = urlparse(base_url).hostname == "openrouter.ai"
        self.client = AsyncOpenAI(
            base_url=base_url,
            api_key=api_key if api_key is not None else settings.inference_api_key,
            http_client=http_client,
            max_retries=max_retries,
        )
        self.game_type = game_type if game_type is not None else DebateGame()
        self.judge_prompt = self.game_type.judge_prompt


    async def stream(self, messages: list[Message], max_tokens: int = 200, phase: str = "opening") -> AsyncIterator[str]:
        completion = await self.client.chat.completions.create(
            messages=messages,
            model=self.model,
            max_completion_tokens=max_tokens,
            stream=True,
            # Hidden reasoning must not consume the argument budget or appear in output.
            extra_body={"reasoning": {"enabled": False, "exclude": True}} if self.openrouter else None,
        )

        async with completion:
            async for chunk in completion:
                if chunk.choices:
                    choice = chunk.choices[0]
                    delta = choice.delta.content
                    if delta:
                        yield delta
                    if choice.finish_reason is not None:
                        if choice.finish_reason not in {"stop", "length"}:
                            raise ValueError("Cloud inference ended without a completed text turn")
                        return
        # The SDK consumes [DONE] internally and also ends iteration on a dropped
        # response. Only the terminal choice confirms that generation finished.
        raise ValueError("Cloud inference stream is incomplete: missing finish_reason")

    async def judge(self, topic: Topic, pro: dict[str, str], con: dict[str, str]) -> Verdict:
        """Judge both sides' turns; `pro` and `con` are each `{ opening, response }`."""
        completion = await self.client.chat.completions.parse(
            model=self.model,
            messages=[
                {
                    "role": "system",
                    "content": self.judge_prompt
                },
                {
                    "role": "user",
                    "content": self.game_type.format_json(topic, pro, con),
                },
            ],
            response_format=JudgeResponse,
            # Route only to providers that enforce the response schema.
            extra_body={
                "provider": {"require_parameters": True},
                "reasoning": {"enabled": False, "exclude": True},
            } if self.openrouter else None,
        )

        if not completion.choices or completion.choices[0].message.parsed is None:
            raise ValueError("No verdict is returned")
        return completion.choices[0].message.parsed.to_verdict()


class DeviceTurnError(Exception):
    """A BILC device failed a turn: it reported an `ERROR`, was offline, or disconnected mid-turn."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(f"{code}: {message}")


class DeviceLink(Protocol):
    """Where BILC turns are sent (`BilcConnections`); a protocol so tests can fake a device."""

    def turn(self, device_id: UUID, match_id: UUID, messages: list[Message], max_tokens: int, phase: str = "opening") -> AsyncIterator[str]:
        ...


class BilcModelClient(ModelClient):
    """A player's own model: each turn is a `TURN_REQUEST` to their BILC device, and its
    `MATCH_RESPONSE` deltas are yielded as they arrive (PROTOCOL.md, "WebSocket — BILC")."""

    def __init__(self, devices: DeviceLink, device_id: UUID, match_id: UUID):
        self.devices = devices
        self.device_id = device_id
        self.match_id = match_id

    def stream(self, messages: list[Message], max_tokens: int = 200, phase: str = "opening") -> AsyncIterator[str]:
        return self.devices.turn(self.device_id, self.match_id, messages, max_tokens, phase)


class UnavailableModelClient(ModelClient):
    """A player's saved endpoint that was deleted or can't be decrypted: its turn fails like a device's."""

    async def stream(self, messages: list[Message], max_tokens: int = 200, phase: str = "opening") -> AsyncIterator[str]:
        raise DeviceTurnError("MODEL_UNAVAILABLE", "The saved endpoint is no longer available")
        yield  # pragma: no cover - makes this an async generator

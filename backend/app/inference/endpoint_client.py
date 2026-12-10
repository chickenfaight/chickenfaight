"""Players' own OpenAI-compatible endpoints (BYOK). The URL is player-supplied, so every request goes
through a client that:

- resolves the host itself and connects only to public addresses, checked on every new connection (so
  DNS rebinding and redirects can't reach the server's network); TLS still verifies the real hostname;
- never follows redirects and ignores proxy settings from the environment;
- accepts uncompressed responses and caps body bytes before parsing.

`BYOK_ALLOW_PRIVATE_NETWORKS` lifts the address check for local development only."""

import asyncio
import ipaddress
import socket
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpcore2
import httpx2
import openai

from app.config import settings
from app.inference.model_client import OpenAIModelClient

# A 1 MiB body allows room for protocol overhead on short turns and judge responses.
MAX_RESPONSE_BYTES = 1024 * 1024
CHECK_TIMEOUT = 20
CHECK_MESSAGES = [{"role": "user", "content": "Reply with the single word: ready"}]


class BlockedAddressError(httpcore2.ConnectError):
    """The endpoint's host resolves to an address the server must not connect to."""


class EndpointResponseError(openai.OpenAIError):
    """A response rejected by the saved endpoint transport."""


def is_public_address(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:  # e.g. an IPv6 address with a zone ID: link-local, never public
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


class PublicOnlyBackend(httpcore2.AsyncNetworkBackend):
    """Connects only when every address the host resolves to is public, then to that checked address."""

    def __init__(self, allow_private: bool = False):
        self.inner = httpcore2.AnyIOBackend()
        self.allow_private = allow_private

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        try:
            async with asyncio.timeout(timeout):
                infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except (OSError, TimeoutError) as exc:
            raise httpcore2.ConnectError("The endpoint's host could not be resolved") from exc
        addresses = list(dict.fromkeys(info[4][0] for info in infos))
        if not addresses or (not self.allow_private and not all(map(is_public_address, addresses))):
            raise BlockedAddressError("The endpoint's host is not a public address")
        error: Exception | None = None
        for address in addresses:
            try:
                return await self.inner.connect_tcp(address, port, timeout=timeout, local_address=local_address,
                                                    socket_options=socket_options)
            except (httpcore2.ConnectError, httpcore2.ConnectTimeout) as exc:
                error = exc
        raise error

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise BlockedAddressError("Unix sockets are not allowed")

    async def sleep(self, seconds: float) -> None:
        await self.inner.sleep(seconds)


class LimitedStream(httpx2.AsyncByteStream):
    def __init__(self, stream: httpx2.AsyncByteStream, limit: int, request: httpx2.Request):
        self.stream = stream
        self.limit = limit
        self.request = request

    async def __aiter__(self) -> AsyncIterator[bytes]:
        received = 0
        try:
            async for chunk in self.stream:
                received += len(chunk)
                if received > self.limit:
                    raise EndpointResponseError("The endpoint sent too much data")
                yield chunk
        except httpx2.TimeoutException as exc:
            raise openai.APITimeoutError(request=self.request) from exc
        except httpx2.RequestError as exc:
            raise openai.APIConnectionError(message="The endpoint response was interrupted", request=self.request) from exc

    async def aclose(self) -> None:
        await self.stream.aclose()


class SafeTransport(httpx2.AsyncBaseTransport):
    def __init__(self, allow_private: bool, max_response_bytes: int):
        self.inner = httpx2.AsyncHTTPTransport(trust_env=False)
        # httpx2 has no option for the network backend, so its pool is rebuilt with ours;
        # tests/test_endpoint_client.py fails if an upgrade changes this.
        self.inner._pool = httpcore2.AsyncConnectionPool(
            ssl_context=httpx2.create_ssl_context(trust_env=False),
            max_connections=4,
            max_keepalive_connections=2,
            keepalive_expiry=5,
            network_backend=PublicOnlyBackend(allow_private),
        )
        self.max_response_bytes = max_response_bytes

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        request.headers["Accept-Encoding"] = "identity"
        response = await self.inner.handle_async_request(request)
        encodings = response.headers.get_list("Content-Encoding", split_commas=True)
        if any(encoding.strip().lower() != "identity" for encoding in encodings):
            await response.aclose()
            raise EndpointResponseError("The endpoint did not send an uncompressed response")
        response.stream = LimitedStream(response.stream, self.max_response_bytes, request)
        return response

    async def aclose(self) -> None:
        await self.inner.aclose()


def safe_http_client() -> httpx2.AsyncClient:
    return httpx2.AsyncClient(
        transport=SafeTransport(settings.byok_allow_private_networks, max_response_bytes=MAX_RESPONSE_BYTES),
        follow_redirects=False,
        trust_env=False,
        timeout=httpx2.Timeout(30, connect=10),
    )


@dataclass(frozen=True)
class EndpointConfig:
    """A saved endpoint with its key decrypted, held only in memory for one match or check."""
    name: str
    base_url: str
    model: str
    api_key: str | None


def endpoint_client(config: EndpointConfig) -> OpenAIModelClient:
    # No SDK retries: a player's own model gets one attempt (PROTOCOL.md, "Failure outcomes").
    return OpenAIModelClient(
        config.model, base_url=config.base_url,
        # The SDK needs some key; keyless endpoints ignore it.
        api_key=config.api_key or "no-key",
        http_client=safe_http_client(), max_retries=0,
    )


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    code: str | None
    detail: str
    latency_ms: int | None = None


def _caused_by(exc: BaseException, kind: type[BaseException]) -> bool:
    seen = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, kind):
            return True
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return False


def describe_failure(exc: BaseException) -> CheckResult:
    """A fixed message per failure. Never the endpoint's own response, which is untrusted."""
    if _caused_by(exc, BlockedAddressError):
        return CheckResult(False, "ENDPOINT_BLOCKED", "That address is private or local, so the server can't use it. Use a public HTTPS URL.")
    if _caused_by(exc, EndpointResponseError):
        return CheckResult(False, "ENDPOINT_BAD_RESPONSE", "The endpoint response was too large or used an unsupported content encoding.")
    if isinstance(exc, (openai.AuthenticationError, openai.PermissionDeniedError)):
        return CheckResult(False, "ENDPOINT_UNAUTHORIZED", "The endpoint rejected the API key.")
    if isinstance(exc, openai.NotFoundError):
        return CheckResult(False, "ENDPOINT_NOT_FOUND", "The endpoint or model wasn't found. Check that the URL ends in /v1 and the model name is exact.")
    if isinstance(exc, openai.RateLimitError):
        return CheckResult(False, "ENDPOINT_RATE_LIMITED", "The endpoint is rate limiting requests. Try again shortly.")
    if isinstance(exc, (TimeoutError, openai.APITimeoutError)):
        return CheckResult(False, "ENDPOINT_TIMEOUT", f"The endpoint didn't answer within {CHECK_TIMEOUT} seconds.")
    if isinstance(exc, openai.APIStatusError):
        return CheckResult(False, "ENDPOINT_ERROR", f"The endpoint answered with HTTP {exc.status_code}.")
    if isinstance(exc, openai.APIConnectionError):
        return CheckResult(False, "ENDPOINT_UNREACHABLE", "The server couldn't connect to that URL.")
    return CheckResult(False, "ENDPOINT_BAD_RESPONSE", "The endpoint didn't stream an OpenAI-compatible chat completion.")


async def check_endpoint(config: EndpointConfig) -> CheckResult:
    """One tiny streamed completion, the same request shape a match turn uses."""
    client = endpoint_client(config)
    started = time.monotonic()
    try:
        async with asyncio.timeout(CHECK_TIMEOUT):
            text = ""
            async for delta in client.stream(CHECK_MESSAGES, max_tokens=16):
                text += delta
    except Exception as exc:  # every failure becomes a fixed, safe message
        return describe_failure(exc)
    finally:
        await client.client.close()
    latency = round((time.monotonic() - started) * 1000)
    if not text.strip():
        return CheckResult(False, "ENDPOINT_BAD_RESPONSE", "The model answered with no text.", latency)
    return CheckResult(True, None, "Check passed. The model answered.", latency)

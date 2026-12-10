"""Players' own endpoints (BYOK) go through a client that only reaches public addresses, never follows
redirects, caps response size, and reports failures with fixed messages. Real sockets on loopback."""
import json
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4

import httpx2
import pytest

from app.config import settings
from app.inference import endpoint_client
from app.inference.endpoint_client import EndpointConfig, check_endpoint, is_public_address
from app.services import endpoint_secrets
from app.services.endpoint_secrets import EndpointSecretError

SSE = (b'data: {"choices":[{"index":0,"delta":{"content":"ready"},"finish_reason":null}]}\n\n'
       b'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n')


@pytest.fixture
def server():
    state = {"status": 200, "body": SSE, "headers": {}, "auth": []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            state["auth"].append(self.headers.get("Authorization"))
            self.send_response(state["status"])
            self.send_header("Content-Type", "text/event-stream")
            for name, value in state["headers"].items():
                self.send_header(name, value)
            self.end_headers()
            try:
                self.wfile.write(state["body"])
            except (BrokenPipeError, ConnectionResetError):
                pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{httpd.server_port}/v1"
    yield state
    httpd.shutdown()


@pytest.fixture
def private_allowed(monkeypatch):
    monkeypatch.setattr(endpoint_client, "settings", replace(settings, byok_allow_private_networks=True))


@pytest.mark.parametrize("address, public", [
    ("8.8.8.8", True), ("2606:4700:4700::1111", True),
    ("127.0.0.1", False), ("10.1.2.3", False), ("172.16.0.1", False), ("192.168.1.1", False),
    ("169.254.169.254", False), ("100.64.0.1", False), ("0.0.0.0", False), ("::1", False),
    ("fe80::1", False), ("fd00::1", False), ("::ffff:127.0.0.1", False), ("224.0.0.1", False), ("fe80::1%eth0", False),
])
def test_only_global_addresses_are_public(address, public):
    assert is_public_address(address) is public


async def test_private_addresses_are_refused_before_any_request(server):
    result = await check_endpoint(EndpointConfig("Local", server["url"], "m", "secret"))
    assert (result.ok, result.code) == (False, "ENDPOINT_BLOCKED")
    assert server["auth"] == []  # the key never left the server


async def test_a_working_endpoint_answers_and_gets_the_key(server, private_allowed):
    result = await check_endpoint(EndpointConfig("Local", server["url"], "m", "secret"))
    assert (result.ok, result.code) == (True, None) and result.latency_ms is not None
    assert server["auth"] == ["Bearer secret"]


@pytest.mark.parametrize("status, code", [(401, "ENDPOINT_UNAUTHORIZED"), (404, "ENDPOINT_NOT_FOUND"),
                                          (429, "ENDPOINT_RATE_LIMITED"), (500, "ENDPOINT_ERROR")])
async def test_failures_get_fixed_messages_never_the_endpoints_text(server, private_allowed, status, code):
    server["status"], server["body"] = status, b'{"error": {"message": "<script>steal()</script>"}}'
    result = await check_endpoint(EndpointConfig("Local", server["url"], "m", None))
    assert (result.ok, result.code) == (False, code)
    assert "script" not in result.detail
    assert server["auth"] == ["Bearer no-key"]  # one attempt, no SDK retries


async def test_redirects_are_not_followed(server, private_allowed):
    server["status"], server["headers"], server["body"] = 307, {"Location": "http://169.254.169.254/latest"}, b""
    result = await check_endpoint(EndpointConfig("Local", server["url"], "m", "secret"))
    assert result.ok is False and len(server["auth"]) == 1


@pytest.fixture
def mock_endpoint_response(monkeypatch):
    class Body(httpx2.AsyncByteStream):
        closed = False
        read = False

        async def __aiter__(self):
            self.read = True
            yield SSE[:20]
            if self.error is not None:
                raise self.error
            yield SSE[20:]

        async def aclose(self):
            self.closed = True

    def set_response(status=200, encoding=None, error=None):
        body = Body()
        body.error = error
        headers = {"Content-Type": "text/event-stream"}
        if encoding is not None:
            headers["Content-Encoding"] = encoding

        async def reply(transport, request):
            assert request.headers["Accept-Encoding"] == "identity"
            return httpx2.Response(status, headers=headers, stream=body)

        monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", reply)
        return body

    return set_response


@pytest.mark.parametrize("encoding", [None, "Identity"])
async def test_plain_responses_are_accepted_at_the_limit(mock_endpoint_response, monkeypatch, encoding):
    body = mock_endpoint_response(encoding=encoding)
    monkeypatch.setattr(endpoint_client, "MAX_RESPONSE_BYTES", len(SSE))
    result = await check_endpoint(EndpointConfig("Test", "https://example.com/v1", "m", None))
    assert (result.ok, result.code) == (True, None)
    assert body.read and body.closed


@pytest.mark.parametrize("status", [200, 500])
async def test_oversized_responses_are_cut_off(mock_endpoint_response, monkeypatch, status):
    body = mock_endpoint_response(status=status)
    monkeypatch.setattr(endpoint_client, "MAX_RESPONSE_BYTES", len(SSE) - 1)
    result = await check_endpoint(EndpointConfig("Test", "https://example.com/v1", "m", None))
    assert (result.ok, result.code) == (False, "ENDPOINT_BAD_RESPONSE")
    assert body.read and body.closed


@pytest.mark.parametrize("status", [200, 500])
async def test_unsupported_encoding_closes_response_without_reading_body(mock_endpoint_response, status):
    body = mock_endpoint_response(status=status, encoding="unsupported")
    result = await check_endpoint(EndpointConfig("Test", "https://example.com/v1", "m", None))
    assert (result.ok, result.code) == (False, "ENDPOINT_BAD_RESPONSE")
    assert body.closed and not body.read


@pytest.mark.parametrize("error, code", [(httpx2.ReadError, "ENDPOINT_UNREACHABLE"), (httpx2.ReadTimeout, "ENDPOINT_TIMEOUT")])
async def test_response_read_errors_get_safe_status_and_close(mock_endpoint_response, error, code):
    body = mock_endpoint_response(error=error("Private network details"))
    result = await check_endpoint(EndpointConfig("Test", "https://example.com/v1", "m", None))
    assert (result.ok, result.code) == (False, code)
    assert "Private network details" not in result.detail
    assert body.read and body.closed


def test_keys_are_sealed_to_their_row(monkeypatch):
    key = bytes(range(32))
    monkeypatch.setattr(endpoint_secrets, "keys", lambda: (key,))
    endpoint_id, user_id = uuid4(), uuid4()
    blob = endpoint_secrets.encrypt("sk-secret", endpoint_id=endpoint_id, user_id=user_id)
    assert b"sk-secret" not in blob
    assert endpoint_secrets.decrypt(blob, endpoint_id=endpoint_id, user_id=user_id) == "sk-secret"
    assert blob != endpoint_secrets.encrypt("sk-secret", endpoint_id=endpoint_id, user_id=user_id)  # fresh nonce
    with pytest.raises(EndpointSecretError):
        endpoint_secrets.decrypt(blob, endpoint_id=uuid4(), user_id=user_id)  # copied to another row
    with pytest.raises(EndpointSecretError):
        endpoint_secrets.decrypt(blob[:-1] + bytes([blob[-1] ^ 1]), endpoint_id=endpoint_id, user_id=user_id)
    # Rotation: a new first key encrypts, and the old one still decrypts.
    monkeypatch.setattr(endpoint_secrets, "keys", lambda: (bytes(32), key))
    assert endpoint_secrets.decrypt(blob, endpoint_id=endpoint_id, user_id=user_id) == "sk-secret"
    monkeypatch.setattr(endpoint_secrets, "keys", lambda: (bytes(32),))
    with pytest.raises(EndpointSecretError):
        endpoint_secrets.decrypt(blob, endpoint_id=endpoint_id, user_id=user_id)


async def test_a_host_with_any_private_address_is_refused(monkeypatch):
    """DNS answers are checked on every connection, and one private address among public ones blocks
    the host, so rebinding or a mixed answer can't reach the server's network."""
    import asyncio
    import socket

    answers = [("93.184.215.14", 443), ("10.0.0.5", 443)]

    async def getaddrinfo(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", address) for address in answers]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", getaddrinfo)
    backend = endpoint_client.PublicOnlyBackend()
    with pytest.raises(endpoint_client.BlockedAddressError):
        await backend.connect_tcp("api.example.com", 443, timeout=5)
    answers[:] = [("::ffff:192.168.1.1", 443)]
    with pytest.raises(endpoint_client.BlockedAddressError):
        await backend.connect_tcp("api.example.com", 443, timeout=5)
    with pytest.raises(endpoint_client.BlockedAddressError):
        await backend.connect_unix_socket("/var/run/docker.sock")

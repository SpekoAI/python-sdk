"""Provider-direct Gemini Live sessions with customer credentials."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import time
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

import httpx
from pydantic import BaseModel, SecretStr
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import WebSocketException

from spekoai._http import raise_for_status
from spekoai.errors import SpekoConfigError

_ADAPTER = "google.live.v1"
_PROVIDER_URL = (
    "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta."
    "GenerativeService.BidiGenerateContentConstrained"
)
# The WebSocket request target contains the ephemeral token. Use a private
# logger with protocol output suppressed even when the application enables debug logs.
_TRANSPORT_LOGGER = logging.Logger("spekoai.realtime.transport", level=logging.CRITICAL + 1)


class _NoRedirectSocket(connect):
    def process_redirect(self, exc: Exception) -> Exception:
        return exc


class _Route(BaseModel):
    provider: str
    transport: str
    adapter: str
    model: str
    endpoint: str
    credential: Optional[object] = None
    voice: Optional[str] = None


class _Telemetry(BaseModel):
    endpoint: str
    token: SecretStr


class _Execution(BaseModel):
    placement: str
    provider_route: str
    credential_source: str


class _Plan(BaseModel):
    session_id: str
    attempt_id: str
    expires_at: datetime
    execution: _Execution
    route: _Route
    telemetry: _Telemetry


def _validate_plan(plan: _Plan, origin: httpx.URL) -> None:
    route = plan.route
    if (
        plan.execution != _Execution(
            placement="client", provider_route="provider_direct", credential_source="byok"
        )
        or (route.provider, route.adapter, route.transport) != ("google", _ADAPTER, "websocket")
        or route.endpoint != _PROVIDER_URL
        or route.credential is not None
        or plan.expires_at.tzinfo is None
        or plan.expires_at <= datetime.now(timezone.utc)
        or not re.fullmatch(r"(?:models/)?[a-zA-Z0-9._-]{1,128}", route.model)
    ):
        raise ValueError("The cell did not issue a usable BYOK Gemini Live client plan.")
    telemetry = urlsplit(plan.telemetry.endpoint)
    if (
        telemetry.scheme != "https"
        or origin.scheme != "https"
        or telemetry.hostname != origin.host
        or (telemetry.port or 443) != (origin.port or 443)
        or telemetry.path != "/v1/runtime-events"
        or telemetry.username is not None
        or telemetry.password is not None
        or telemetry.query
        or telemetry.fragment
    ):
        raise ValueError("The telemetry endpoint is outside the API origin.")


class AsyncRealtimeSession:
    """Direct Gemini Live PCM16 input, manual audio commit and tool results."""

    input_sample_rate = 16000
    output_sample_rate = 24000

    def __init__(self, socket: ClientConnection, plan: _Plan, http: httpx.AsyncClient) -> None:
        self._socket = socket
        self._plan = plan
        self._http = http
        self._tool_names: dict[str, str] = {}
        self._tool_result_lock = asyncio.Lock()
        self._close_task: Optional[asyncio.Task[None]] = None

    @property
    def session_id(self) -> str:
        return self._plan.session_id

    @property
    def expires_at(self) -> datetime:
        return self._plan.expires_at

    async def _send(self, frame: dict[str, Any]) -> None:
        await self._socket.send(json.dumps(frame))

    async def send_audio(self, pcm: bytes) -> None:
        if not pcm or len(pcm) % 2:
            raise ValueError("Expected nonempty mono PCM16 at 16000 Hz.")
        await self._send({
            "realtimeInput": {"audio": {
                "mimeType": "audio/pcm;rate=16000",
                "data": base64.b64encode(pcm).decode("ascii"),
            }},
        })

    async def commit(self) -> None:
        await self._send({"realtimeInput": {"audioStreamEnd": True}})

    async def receive(self) -> dict[str, Any]:
        """Read the next provider frame. Use a single receive loop."""
        frame = json.loads(await self._socket.recv())
        for call in frame.get("toolCall", {}).get("functionCalls", ()):
            self._tool_names[call["id"]] = call["name"]
        for call_id in frame.get("toolCallCancellation", {}).get("ids", ()):
            self._tool_names.pop(call_id, None)
        return frame

    async def send_tool_result(self, call_id: str, output: Any) -> None:
        """Reply to a tool call observed in receive()."""
        async with self._tool_result_lock:
            name = self._tool_names.get(call_id)
            if name is None:
                raise ValueError("Unknown or cancelled Gemini Live tool call.")
            if isinstance(output, str):
                try:
                    output = json.loads(output)
                except ValueError:
                    pass
            response = output if isinstance(output, dict) else {"result": output}
            await self._send({
                "toolResponse": {"functionResponses": [
                    {"id": call_id, "name": name, "response": response},
                ]},
            })
            self._tool_names.pop(call_id, None)

    async def _event(self, kind: str, sequence: int, **data: Any) -> None:
        plan = self._plan
        event = {
            "type": kind, "event_id": str(uuid4()), "session_id": plan.session_id,
            "attempt_id": plan.attempt_id, "sequence": sequence,
            "created_at_ms": time.time_ns() // 1_000_000,
        }
        if data:
            event["data"] = data
        try:
            await self._http.post(
                plan.telemetry.endpoint, json={"events": [event]}, timeout=2,
                headers={"Authorization": f"Bearer {plan.telemetry.token.get_secret_value()}"},
                follow_redirects=False,
            )
        except (httpx.HTTPError, RuntimeError):
            pass

    async def close(self) -> None:
        if self._close_task is None:
            self._close_task = asyncio.create_task(self._close())
        await asyncio.shield(self._close_task)

    async def _close(self) -> None:
        try:
            await self._socket.close()
        finally:
            await self._event("session.closed", 2)

    async def __aenter__(self) -> AsyncRealtimeSession:
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.close()


async def connect_realtime(
    http: httpx.AsyncClient,
    *,
    model: str,
    provider_token: str,
    instructions: Optional[str],
    tools: Sequence[dict[str, Any]],
    idempotency_key: Optional[str],
) -> AsyncRealtimeSession:
    if http.base_url.scheme != "https":
        raise SpekoConfigError("Provider-direct realtime requires an HTTPS API host.")
    if not re.fullmatch(r"(?:models/)?[a-zA-Z0-9._-]{1,128}", model):
        raise ValueError("Expected a Gemini Live model name.")
    if not re.fullmatch(r"auth_tokens/[^\s/?#]+", provider_token):
        raise ValueError("Expected a Gemini Live ephemeral token from your own Google project.")
    response = await http.post(
        "/v1/session-plans",
        headers={
            "Idempotency-Key": idempotency_key or str(uuid4()),
            "Speko-Protocol-Revision": "3",
        },
        json={
            "kind": "realtime", "protocol": "speko.voice.v0", "protocol_revision": 3,
            "runtime": {
                "name": "python-sdk-realtime", "version": "1.0.0",
                "instance_id": "python-sdk-realtime", "placement": "client",
                "provider_routes": ["provider_direct"], "adapters": [_ADAPTER],
            },
            "execution": {
                "provider_route": "provider_direct", "credential_source": "byok",
                "relay_policy": "forbidden",
            },
            "request": {"provider": "google", "model": model.removeprefix("models/")},
            "media": {"encoding": "pcm_s16le", "sample_rate_hz": 16000, "channels": 1},
        },
        follow_redirects=False,
    )
    raise_for_status(response)
    try:
        plan = _Plan.model_validate(response.json())
    except ValueError:
        raise ValueError("The cell returned an invalid realtime plan.") from None
    _validate_plan(plan, http.base_url)
    route = plan.route
    generation: dict[str, Any] = {"responseModalities": ["AUDIO"]}
    if route.voice:
        generation["speechConfig"] = {
            "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": route.voice}}
        }
    model_name = route.model if route.model.startswith("models/") else f"models/{route.model}"
    setup: dict[str, Any] = {
        "model": model_name, "generationConfig": generation,
        "inputAudioTranscription": {}, "outputAudioTranscription": {},
    }
    if instructions is not None:
        setup["systemInstruction"] = {"parts": [{"text": instructions}]}
    if tools:
        setup["tools"] = [{"functionDeclarations": list(tools)}]
    payload = json.dumps({"setup": setup})
    query = urlencode({"access_token": provider_token})
    started = time.monotonic()
    try:
        socket = await _NoRedirectSocket(
            f"{_PROVIDER_URL}?{query}", open_timeout=10, logger=_TRANSPORT_LOGGER
        )
    except (OSError, WebSocketException, asyncio.TimeoutError):
        raise ConnectionError("Could not connect to Gemini Live.") from None
    session = AsyncRealtimeSession(socket, plan, http)
    try:
        await socket.send(payload)
        frame = json.loads(await asyncio.wait_for(socket.recv(), timeout=10))
        if "setupComplete" not in frame:
            raise ConnectionError("Gemini Live did not accept the session setup.")
        elapsed_ms = int((time.monotonic() - started) * 1000)
        await session._event("session.opened", 1, provider_open_ms=elapsed_ms)
    except BaseException:
        await session.close()
        raise
    return session

"""Provider-direct Gemini Live sessions with managed or customer credentials."""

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
from websockets.frames import Frame, Opcode
from websockets.protocol import Event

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


class _MeteredSocket(ClientConnection):
    peer_closed_at: Optional[float] = None

    def process_event(self, event: Event) -> None:
        if isinstance(event, Frame) and event.opcode == Opcode.CLOSE and self.peer_closed_at is None:
            self.peer_closed_at = time.monotonic()
        super().process_event(event)


class _NoRedirectSocket(connect):
    def process_redirect(self, exc: Exception) -> Exception:
        return exc


class _Credential(BaseModel):
    kind: str
    value: SecretStr
    expires_at: datetime


class _Route(BaseModel):
    provider: str
    transport: str
    adapter: str
    model: str
    endpoint: str
    credential: Optional[_Credential] = None
    voice: Optional[str] = None


class _Telemetry(BaseModel):
    endpoint: str
    token: SecretStr
    flush_interval_ms: Optional[int] = None


class _Execution(BaseModel):
    placement: str
    provider_route: str
    credential_source: str


class _Usage(BaseModel):
    unit: str
    authorized_units: int


class _Reservation(BaseModel):
    usage: _Usage


class _Plan(BaseModel):
    session_id: str
    attempt_id: str
    expires_at: datetime
    execution: _Execution
    route: _Route
    telemetry: _Telemetry
    reservation: Optional[_Reservation] = None


def _validate_plan(plan: _Plan, origin: httpx.URL, source: str) -> None:
    route = plan.route
    if (
        plan.execution != _Execution(
            placement="client", provider_route="provider_direct", credential_source=source
        )
        or (route.provider, route.adapter, route.transport) != ("google", _ADAPTER, "websocket")
        or route.endpoint != _PROVIDER_URL
        or plan.expires_at.tzinfo is None
        or plan.expires_at <= datetime.now(timezone.utc)
        or not re.fullmatch(r"(?:models/)?[a-zA-Z0-9._-]{1,128}", route.model)
    ):
        raise ValueError(f"The cell did not issue a usable {source.upper()} Gemini Live client plan.")
    if source == "managed":
        credential = route.credential
        usage = plan.reservation.usage if plan.reservation else None
        interval = plan.telemetry.flush_interval_ms
        if (
            credential is None or credential.kind != "bearer"
            or credential.expires_at.tzinfo is None or credential.expires_at <= datetime.now(timezone.utc)
            or usage is None or usage.unit != "duration_seconds" or usage.authorized_units <= 0
            or interval is None or not 1000 <= interval <= 60_000
        ):
            raise ValueError("The cell did not issue a usable managed Gemini Live credential and allowance.")
    elif route.credential is not None:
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

    def __init__(self, socket: _MeteredSocket, plan: _Plan, http: httpx.AsyncClient) -> None:
        self._socket = socket
        self._plan = plan
        self._http = http
        self._tool_names: dict[str, str] = {}
        self._tool_result_lock = asyncio.Lock()
        self._close_task: Optional[asyncio.Task[None]] = None
        self._finish_task: Optional[asyncio.Task[None]] = None
        self._report_task: Optional[asyncio.Task[None]] = None
        self._disconnect_task: Optional[asyncio.Task[None]] = None
        self._opened_at: Optional[float] = None
        self._closed_at: Optional[float] = None
        self._sequence = 0
        self._authorized_ms = (
            plan.reservation.usage.authorized_units * 1000
            if plan.execution.credential_source == "managed" and plan.reservation is not None else None
        )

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

    def _event(self, kind: str, **data: Any) -> dict[str, Any]:
        plan = self._plan
        self._sequence += 1
        event = {
            "type": kind, "event_id": str(uuid4()), "session_id": plan.session_id,
            "attempt_id": plan.attempt_id, "sequence": self._sequence,
            "created_at_ms": time.time_ns() // 1_000_000,
        }
        if data:
            event["data"] = data
        return event

    async def _send_events(self, events: list[dict[str, Any]], *, terminal_usage: bool = False) -> None:
        telemetry = self._plan.telemetry
        for _ in range(2 if terminal_usage else 1):
            try:
                response = await self._http.post(
                    telemetry.endpoint, json={"events": events}, timeout=2,
                    headers={"Authorization": f"Bearer {telemetry.token.get_secret_value()}"},
                    follow_redirects=False,
                )
                if response.status_code < 500 and response.status_code != 429:
                    return
            except (httpx.HTTPError, RuntimeError):
                pass

    def _usage_event(self, authorized_ms: int) -> dict[str, Any]:
        assert self._opened_at is not None
        observed_at = self._closed_at
        if observed_at is None:
            observed_at = self._socket.peer_closed_at
        if observed_at is None:
            observed_at = time.monotonic()
        elapsed_ms = max(0, int((observed_at - self._opened_at) * 1000))
        return self._event(
            "usage.reported", unit="duration_seconds", quantity_millis=min(authorized_ms, elapsed_ms)
        )

    async def _report_periodically(self, authorized_ms: int, interval: float) -> None:
        while self._closed_at is None and self._socket.peer_closed_at is None:
            await asyncio.sleep(interval)
            if self._closed_at is None and self._socket.peer_closed_at is None:
                await self._send_events([self._usage_event(authorized_ms)])

    async def _observe_disconnect(self) -> None:
        await self._socket.wait_closed()
        self._freeze_clock()
        await self._finish()

    def _freeze_clock(self) -> None:
        if self._closed_at is None:
            peer_closed_at = self._socket.peer_closed_at
            self._closed_at = peer_closed_at if peer_closed_at is not None else time.monotonic()
        if self._report_task is not None:
            self._report_task.cancel()

    async def _opened(self, started: float) -> None:
        self._opened_at = time.monotonic()
        event = self._event("session.opened", provider_open_ms=max(0, int((self._opened_at - started) * 1000)))
        if self._authorized_ms is not None and self._plan.telemetry.flush_interval_ms is not None:
            self._disconnect_task = asyncio.create_task(self._observe_disconnect())
            self._report_task = asyncio.create_task(self._report_periodically(
                self._authorized_ms, self._plan.telemetry.flush_interval_ms / 1000
            ))
        await self._send_events([event])

    def _finish(self) -> asyncio.Task[None]:
        if self._finish_task is None:
            events = []
            if self._opened_at is not None and self._authorized_ms is not None:
                events.append(self._usage_event(self._authorized_ms))
            events.append(self._event("session.closed"))
            self._finish_task = asyncio.create_task(
                self._send_events(events, terminal_usage=self._authorized_ms is not None)
            )
        return self._finish_task

    async def close(self) -> None:
        if self._close_task is None:
            self._freeze_clock()
            self._close_task = asyncio.create_task(self._close())
        await asyncio.shield(self._close_task)

    async def _close(self) -> None:
        try:
            await self._socket.close()
        finally:
            await self._finish()
            if self._disconnect_task is not None:
                await self._disconnect_task

    async def __aenter__(self) -> AsyncRealtimeSession:
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.close()


async def connect_realtime(
    http: httpx.AsyncClient,
    *,
    model: str,
    provider_token: Optional[str],
    instructions: Optional[str],
    tools: Sequence[dict[str, Any]],
    idempotency_key: Optional[str],
) -> AsyncRealtimeSession:
    if http.base_url.scheme != "https":
        raise SpekoConfigError("Provider-direct realtime requires an HTTPS API host.")
    if not re.fullmatch(r"(?:models/)?[a-zA-Z0-9._-]{1,128}", model):
        raise ValueError("Expected a Gemini Live model name.")
    source = "managed" if provider_token is None else "byok"
    if provider_token is not None and not re.fullmatch(r"auth_tokens/[^\s/?#]+", provider_token):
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
                "provider_route": "provider_direct", "credential_source": source,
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
    _validate_plan(plan, http.base_url, source)
    route = plan.route
    if source == "managed" and route.credential is not None:
        provider_token = route.credential.value.get_secret_value()
        if not re.fullmatch(r"auth_tokens/[^\s/?#]+", provider_token):
            raise ValueError("The cell returned an invalid Gemini Live ephemeral token.")
    generation: dict[str, Any] = {"responseModalities": ["AUDIO"]}
    if route.model.endswith("-extended-thinking"):
        generation["thinkingConfig"] = {"thinkingLevel": "low"}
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
            f"{_PROVIDER_URL}?{query}", open_timeout=10, logger=_TRANSPORT_LOGGER,
            create_connection=_MeteredSocket,
        )
    except (OSError, WebSocketException, asyncio.TimeoutError):
        raise ConnectionError("Could not connect to Gemini Live.") from None
    session = AsyncRealtimeSession(socket, plan, http)
    try:
        await socket.send(payload)
        frame = json.loads(await asyncio.wait_for(socket.recv(), timeout=10))
        if "setupComplete" not in frame:
            raise ConnectionError("Gemini Live did not accept the session setup.")
        await session._opened(started)
    except BaseException:
        await session.close()
        raise
    return session

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from spekoai import AsyncSpeko, SpekoConfigError
from spekoai import realtime as direct


def plan(endpoint=direct._PROVIDER_URL):
    return {
        "session_id": "sess_test",
        "attempt_id": "att_test",
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat(),
        "execution": {
            "placement": "client", "provider_route": "provider_direct",
            "credential_source": "byok",
        },
        "route": {
            "provider": "google", "adapter": "google.live.v1", "transport": "websocket",
            "model": "gemini-live-test", "endpoint": endpoint,
        },
        "telemetry": {"endpoint": "https://cell.example.test/v1/runtime-events", "token": "plan"},
    }


async def test_direct_audio_commit_and_tool_result(monkeypatch, respx_mock):
    create = respx_mock.post("https://cell.example.test/v1/session-plans").mock(
        return_value=httpx.Response(201, json=plan())
    )
    events = respx_mock.post("https://cell.example.test/v1/runtime-events").mock(
        return_value=httpx.Response(204)
    )
    socket = AsyncMock()
    socket.peer_closed_at = None
    socket.recv.side_effect = [
        '{"setupComplete":{}}',
        '{"toolCall":{"functionCalls":[{"id":"call_1","name":"lookup","args":{}}]}}',
    ]
    dial = AsyncMock(return_value=socket)
    monkeypatch.setattr(direct, "_NoRedirectSocket", dial)
    async with AsyncSpeko(api_key="sk_speko_test", base_url="https://cell.example.test") as sdk:
        session = await sdk.connect_realtime(
            model="models/gemini-live-test", tools=[{"name": "lookup", "parameters": {"type": "object"}}],
            provider_token="auth_tokens/provider-token",
            idempotency_key="realtime-test",
        )
        async with session:
            await session.send_audio(b"\x00\x01")
            await session.commit()
            await session.receive()
            await session.send_tool_result("call_1", {"ok": True})
            with pytest.raises(ValueError, match="Unknown or cancelled"):
                await session.send_tool_result("call_1", {"ok": True})
    issued = create.calls.last.request
    assert issued.headers["authorization"] == "Bearer sk_speko_test"
    assert issued.headers["idempotency-key"] == "realtime-test"
    assert issued.headers["speko-protocol-revision"] == "3"
    request = json.loads(issued.content)
    assert request["runtime"]["placement"] == "client"
    assert request["request"]["model"] == "gemini-live-test"
    assert request["execution"]["relay_policy"] == "forbidden"
    assert request["execution"]["credential_source"] == "byok"
    assert b"provider-token" not in issued.content
    dial.assert_awaited_once_with(
        direct._PROVIDER_URL + "?access_token=auth_tokens%2Fprovider-token", open_timeout=10,
        logger=direct._TRANSPORT_LOGGER, create_connection=direct._MeteredSocket,
    )
    assert not direct._TRANSPORT_LOGGER.isEnabledFor(logging.DEBUG)
    setup, audio, commit, tool = [json.loads(call.args[0]) for call in socket.send.await_args_list]
    assert "sessionResumption" not in setup["setup"]
    assert audio == {"realtimeInput": {"audio": {"mimeType": "audio/pcm;rate=16000", "data": "AAE="}}}
    assert commit == {"realtimeInput": {"audioStreamEnd": True}}
    assert tool == {"toolResponse": {"functionResponses": [
        {"id": "call_1", "name": "lookup", "response": {"ok": True}},
    ]}}
    assert [json.loads(call.request.content)["events"][0]["type"] for call in events.calls] == [
        "session.opened", "session.closed",
    ]
    assert all(call.request.headers["authorization"] == "Bearer plan" for call in events.calls)
    socket.close.assert_awaited_once()


async def test_refuses_a_non_provider_plan_before_dial(monkeypatch, respx_mock):
    respx_mock.post("https://cell.example.test/v1/session-plans").mock(
        return_value=httpx.Response(201, json=plan("wss://unexpected.example.test/"))
    )
    dial = AsyncMock()
    monkeypatch.setattr(direct, "_NoRedirectSocket", dial)
    async with AsyncSpeko(api_key="sk_speko_test", base_url="https://cell.example.test") as sdk:
        with pytest.raises(ValueError, match="usable BYOK Gemini Live client plan"):
            await sdk.connect_realtime(model="gemini-live-test", provider_token="auth_tokens/token")
    dial.assert_not_called()


async def test_realtime_refuses_a_cleartext_cell_before_posting(respx_mock):
    async with AsyncSpeko(api_key="sk_speko_test", base_url="http://cell.example.test") as sdk:
        with pytest.raises(SpekoConfigError, match="HTTPS"):
            await sdk.connect_realtime(model="gemini-live-test", provider_token="auth_tokens/token")
    assert not respx_mock.calls


@pytest.mark.parametrize(("elapsed", "expected"), [(0.75, 750), (8.0, 2000)])
async def test_managed_direct_close_retries_the_same_bounded_report(monkeypatch, respx_mock, elapsed, expected):
    import asyncio

    managed = plan()
    managed["execution"]["credential_source"] = "managed"
    managed["route"]["credential"] = {
        "kind": "bearer",
        "value": "auth_tokens/managed-test",
        "expires_at": managed["expires_at"],
    }
    managed["reservation"] = {"usage": {"unit": "duration_seconds", "authorized_units": 2}}
    managed["telemetry"]["flush_interval_ms"] = 60_000
    create = respx_mock.post("https://cell.example.test/v1/session-plans").mock(
        return_value=httpx.Response(201, json=managed)
    )
    events = respx_mock.post("https://cell.example.test/v1/runtime-events").mock(
        side_effect=[httpx.Response(204), httpx.Response(503), httpx.Response(204)]
    )
    clock = SimpleNamespace(monotonic=lambda: current, time_ns=direct.time.time_ns)
    current = 10.0
    monkeypatch.setattr(direct, "time", clock)
    closed = asyncio.Event()
    socket = AsyncMock()
    socket.peer_closed_at = None
    socket.recv.return_value = '{"setupComplete":{}}'
    socket.wait_closed.side_effect = closed.wait
    async def slow_close():
        nonlocal current
        current += 7
        closed.set()

    socket.close.side_effect = slow_close
    dial = AsyncMock(return_value=socket)
    monkeypatch.setattr(direct, "_NoRedirectSocket", dial)
    async with AsyncSpeko(api_key="sk_speko_test", base_url="https://cell.example.test") as sdk:
        session = await sdk.connect_realtime(model="gemini-live-test")
        current += elapsed
        await session.close()
    assert json.loads(create.calls.last.request.content)["execution"]["credential_source"] == "managed"
    assert dial.await_args.args[0].endswith("?access_token=auth_tokens%2Fmanaged-test")
    assert events.calls[1].request.content == events.calls[2].request.content
    terminal = json.loads(events.calls[1].request.content)["events"]
    assert terminal[0]["attempt_id"] == "att_test"
    assert terminal[0]["type"] == "usage.reported"
    assert terminal[0]["data"] == {"unit": "duration_seconds", "quantity_millis": expected}
    assert terminal[1]["type"] == "session.closed"


async def test_managed_provider_close_stops_reporting_while_periodic_post_is_pending(monkeypatch, respx_mock):
    import asyncio

    managed = plan()
    managed["execution"]["credential_source"] = "managed"
    managed["route"].update({
        "model": "gemini-3.8-live-extended-thinking",
        "credential": {
            "kind": "bearer", "value": "auth_tokens/managed-test", "expires_at": managed["expires_at"],
        },
    })
    managed["reservation"] = {"usage": {"unit": "duration_seconds", "authorized_units": 10}}
    managed["telemetry"]["flush_interval_ms"] = 1000
    respx_mock.post("https://cell.example.test/v1/session-plans").mock(
        return_value=httpx.Response(201, json=managed)
    )
    periodic_pending = asyncio.Event()
    closed = asyncio.Event()
    received = []

    async def accept(request):
        payload = json.loads(request.content)["events"]
        received.append(payload)
        if len(payload) == 1 and payload[0]["type"] == "usage.reported":
            periodic_pending.set()
            await asyncio.Future()
        return httpx.Response(204)

    respx_mock.post("https://cell.example.test/v1/runtime-events").mock(side_effect=accept)
    socket = AsyncMock()
    socket.peer_closed_at = None
    socket.recv.return_value = '{"setupComplete":{}}'
    socket.wait_closed.side_effect = closed.wait
    monkeypatch.setattr(direct, "_NoRedirectSocket", AsyncMock(return_value=socket))
    current = 10.0
    monkeypatch.setattr(direct, "time", SimpleNamespace(monotonic=lambda: current, time_ns=direct.time.time_ns))
    async with AsyncSpeko(api_key="sk_speko_test", base_url="https://cell.example.test") as sdk:
        session = await sdk.connect_realtime(model="gemini-3.8-live-extended-thinking")
        current = 11.0
        await asyncio.wait_for(periodic_pending.wait(), 3)
        current = 11.5
        monkeypatch.setattr(direct.ClientConnection, "process_event", lambda self, event: None)
        peer = direct._MeteredSocket.__new__(direct._MeteredSocket)
        peer.process_event(direct.Frame(direct.Opcode.CLOSE, b""))
        socket.peer_closed_at = peer.peer_closed_at
        current = 15.0
        closed.set()
        await asyncio.wait_for(session._disconnect_task, 3)
        current = 17.0
        await session.close()
    assert json.loads(socket.send.await_args.args[0])["setup"]["generationConfig"]["thinkingConfig"] == {
        "thinkingLevel": "low",
    }
    assert [batch[0]["data"]["quantity_millis"] for batch in received[1:]] == [1000, 1500]


class FakeRTCDataChannel:
    model = "gpt-realtime"

    def __init__(self) -> None:
        self.readyState = "connecting"
        self.sent: list[str] = []
        self.listeners: dict[str, object] = {}

    def on(self, event: str):
        def register(listener):
            self.listeners[event] = listener
            return listener

        return register

    def open(self) -> None:
        self.readyState = "open"
        listener = self.listeners.get("open")
        if callable(listener):
            listener()

    def send(self, payload: str) -> None:
        self.sent.append(payload)
        if json.loads(payload).get("type") == "session.update":
            listener = self.listeners.get("message")
            if callable(listener):
                listener(json.dumps({"type": "session.updated", "session": {"model": self.model}}))

    def close(self) -> None:
        self.readyState = "closed"
        listener = self.listeners.get("close")
        if callable(listener):
            listener()


class FakeRTCPeerConnection:
    instances: list["FakeRTCPeerConnection"] = []

    def __init__(self) -> None:
        self.connectionState = "new"
        self.localDescription = None
        self.remote_description = None
        self.channel = FakeRTCDataChannel()
        self.listeners: dict[str, object] = {}
        self.input_track = None
        self.__class__.instances.append(self)

    def on(self, event: str):
        def register(listener):
            self.listeners[event] = listener
            return listener

        return register

    def addTrack(self, track) -> None:  # noqa: N802 - mirrors aiortc
        self.input_track = track

    def createDataChannel(self, label: str) -> FakeRTCDataChannel:  # noqa: N802
        assert label == "oai-events"
        return self.channel

    async def createOffer(self):  # noqa: N802
        return SimpleNamespace(type="offer", sdp="offer-sdp")

    async def setLocalDescription(self, description) -> None:  # noqa: N802
        self.localDescription = description

    async def setRemoteDescription(self, description) -> None:  # noqa: N802
        self.remote_description = description
        self.connectionState = "connected"
        self.channel.open()

    async def close(self) -> None:
        self.connectionState = "closed"


def customer_plan(provider, model):
    adapter, transport, endpoint, _ = direct._ROUTES[provider]
    result = plan(endpoint)
    result["route"].update(provider=provider, adapter=adapter, transport=transport, model=model)
    return result


@pytest.mark.parametrize("manual_turns", [False, True])
async def test_xai_uses_customer_subprotocol_and_pcm(monkeypatch, respx_mock, manual_turns):
    model = "grok-voice-3.0"
    admission = respx_mock.post("https://cell.example.test/v1/session-plans").mock(
        return_value=httpx.Response(201, json=customer_plan("xai", model))
    )
    respx_mock.post("https://cell.example.test/v1/runtime-events").mock(return_value=httpx.Response(204))
    socket = AsyncMock()
    socket.peer_closed_at = None
    socket.recv.side_effect = ['{"type":"session.created"}', '{"type":"session.updated"}']
    closed = asyncio.Event()
    socket.wait_closed.side_effect = closed.wait
    socket.close.side_effect = closed.set
    dial = AsyncMock(return_value=socket)
    monkeypatch.setattr(direct, "_NoRedirectSocket", dial)
    token = "xai-realtime-client-secret-test"
    async with AsyncSpeko(api_key="sk_speko_test", base_url="https://cell.example.test") as sdk:
        with pytest.raises(ValueError, match="Managed direct realtime"):
            await sdk.connect_realtime(provider="xai", model=model)
        for key in ("sk_speko_test", "gwt1.cell-event-token", "eyJheader.payload.signature", "eyJheader..iv.ciphertext.tag", "AIza" + "x" * 35):
            with pytest.raises(ValueError, match="ephemeral token"):
                await sdk.connect_realtime(provider="xai", model=model, provider_token=key)
        assert not admission.called
        async with await sdk.connect_realtime(
            provider="xai", model=model, provider_token=token, manual_turns=manual_turns
        ) as call:
            assert call.input_sample_rate == 24000
            await call.send_audio(b"\x01\x02")
            await call.commit()
            await call.send_tool_result("lookup", {"found": True})
    frames = [json.loads(call.args[0]) for call in socket.send.await_args_list]
    assert frames[0]["session"]["turn_detection"] == (None if manual_turns else {"type": "server_vad"})
    assert frames[0]["session"]["audio"]["input"]["transcription"] == {"model": "grok-transcribe"}
    assert [frame["type"] for frame in frames] == [
        "session.update", "input_audio_buffer.append", "input_audio_buffer.commit",
        *(["response.create"] if manual_turns else []), "conversation.item.create", "response.create",
    ]
    assert dial.call_args.args == (f"wss://api.x.ai/v1/realtime?model={model}",)
    assert dial.call_args.kwargs["subprotocols"] == [f"xai-client-secret.{token}"]
    body = admission.calls.last.request.content
    assert token.encode() not in body
    assert json.loads(body)["execution"]["credential_source"] == "byok"


@pytest.mark.parametrize("model", ["gpt-realtime", "gpt-realtime-2025-08-28"])
async def test_openai_uses_customer_sdp_and_rtp(monkeypatch, respx_mock, model):
    from spekoai import _realtime_webrtc as rtc

    FakeRTCPeerConnection.instances.clear()
    monkeypatch.setattr(rtc, "RTCPeerConnection", FakeRTCPeerConnection)
    monkeypatch.setattr(FakeRTCDataChannel, "model", model)
    admission = respx_mock.post("https://cell.example.test/v1/session-plans").mock(
        return_value=httpx.Response(201, json=customer_plan("openai", "gpt-realtime"))
    )
    respx_mock.post("https://cell.example.test/v1/runtime-events").mock(return_value=httpx.Response(204))
    sdp = respx_mock.post("https://api.openai.com/v1/realtime/calls").mock(
        return_value=httpx.Response(201, text="answer-sdp")
    )
    async with AsyncSpeko(api_key="sk_speko_test", base_url="https://cell.example.test") as sdk:
        opening = sdk.connect_realtime(provider="openai", model="gpt-realtime", provider_token="ek_test")
        if model != "gpt-realtime":
            with pytest.raises(ConnectionError, match="differs from the Cell plan"):
                await opening
            peer, = FakeRTCPeerConnection.instances
            assert peer.connectionState == "closed"
            return
        async with await opening as call:
            peer, = FakeRTCPeerConnection.instances
            assert peer.remote_description.sdp == "answer-sdp"
            assert call.input_sample_rate == 24000
            await call.send_audio(b"\x01\x02")
            await call.commit()
            frame = await peer.input_track.recv()
            assert bytes(frame.planes[0]).startswith(b"\x01\x02")
            await call.send_tool_result("lookup", {"found": True})
    assert peer.connectionState == "closed"
    assert [json.loads(message)["type"] for message in peer.channel.sent] == [
        "session.update", "conversation.item.create", "response.create",
    ]
    request = sdp.calls.last.request
    assert request.headers["authorization"] == "Bearer ek_test"
    assert request.headers["content-type"] == "application/sdp"
    assert request.content == b"offer-sdp"
    assert b"ek_test" not in admission.calls.last.request.content

async def test_openai_does_not_signal_an_expired_plan(monkeypatch, respx_mock):
    from spekoai import _realtime_webrtc as rtc

    FakeRTCPeerConnection.instances.clear()
    monkeypatch.setattr(rtc, "RTCPeerConnection", FakeRTCPeerConnection)
    with pytest.raises(ConnectionError, match="expired"):
        await rtc.open_webrtc(
            "https://api.openai.com/v1/realtime/calls", "ek_test", datetime.now(timezone.utc),
        )
    peer, = FakeRTCPeerConnection.instances
    assert peer.connectionState == "closed"
    assert not respx_mock.calls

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

import json

import httpx
import pytest
import respx

from spekoai import AsyncSpeko, Speko, SpekoApiError, SpekoConfigError
from tests.conftest import BASE, ROUTER
from tests.fixtures.router import LLM_RESPONSE, LLM_STREAM, ROUTER_ERROR, sse

PARAMS = {
    "input": [{"type": "message", "role": "user", "content": [{"type": "text", "text": "Hi"}]}],
    "max_output_tokens": 64,
}


def stream_body(text):
    return httpx.Response(200, text=text, headers={"content-type": "text/event-stream"})


@respx.mock
def test_complete_stream_yields_each_event_and_ends_on_completed(speko):
    route = respx.post(f"{ROUTER}/v1/llm/responses").mock(return_value=stream_body(sse(LLM_STREAM)))
    events = list(speko.complete_stream(**PARAMS))
    assert [e.type for e in events] == [f["event"] for f in LLM_STREAM]
    assert events[2].delta == "Hi"
    request = route.calls.last.request
    assert json.loads(request.content)["stream"] is True
    assert request.headers["accept"] == "text/event-stream"


@respx.mock
def test_complete_stream_reads_crlf_frames(speko):
    body = sse(LLM_STREAM).replace("\n", "\r\n")
    respx.post(f"{ROUTER}/v1/llm/responses").mock(return_value=stream_body(body))
    assert list(speko.complete_stream(**PARAMS))[-1].type == "response.completed"


@respx.mock
def test_complete_stream_raises_the_error_event(speko):
    body = sse([LLM_STREAM[0], {"event": "error", "data": ROUTER_ERROR}])
    respx.post(f"{ROUTER}/v1/llm/responses").mock(return_value=stream_body(body))
    with pytest.raises(SpekoApiError) as exc:
        list(speko.complete_stream(**PARAMS))
    assert exc.value.code == "insufficient_credit"
    assert exc.value.hint == "Top up the workspace balance."
    assert exc.value.retryable is False
    assert exc.value.request_id == "req_1"


@respx.mock
def test_complete_stream_raises_when_truncated(speko):
    respx.post(f"{ROUTER}/v1/llm/responses").mock(return_value=stream_body(sse(LLM_STREAM[:3])))
    with pytest.raises(SpekoApiError) as exc:
        list(speko.complete_stream(**PARAMS))
    assert exc.value.code == "STREAM_TRUNCATED"


@respx.mock
async def test_async_complete_stream(aspeko):
    respx.post(f"{ROUTER}/v1/llm/responses").mock(return_value=stream_body(sse(LLM_STREAM)))
    events = [e async for e in aspeko.complete_stream(**PARAMS)]
    assert events[-1].type == "response.completed"


@respx.mock
def test_router_error_envelope_on_non_2xx(speko):
    respx.post(f"{ROUTER}/v1/llm/responses").respond(status_code=402, json=ROUTER_ERROR)
    with pytest.raises(SpekoApiError) as exc:
        speko.complete(**PARAMS)
    assert exc.value.status == 402
    assert exc.value.code == "insufficient_credit"
    assert exc.value.request_id == "req_1"


@respx.mock
def test_complete_returns_the_response(speko):
    respx.post(f"{ROUTER}/v1/llm/responses").respond(json=LLM_RESPONSE)
    result = speko.complete(**PARAMS)
    assert result.output[0].content[0].text == "Hi!"
    assert result.stop_reason == "stop"


@respx.mock
def test_synthesize_returns_audio_and_route_headers(speko):
    respx.post(f"{ROUTER}/v1/tts/speech").respond(
        content=b"\x01\x02\x03\x04",
        headers={
            "content-type": "application/octet-stream",
            "Speko-Provider": "cartesia",
            "Speko-Model": "sonic-3",
            "Speko-Region": "eu-west-1",
            "Speko-Request-ID": "req_9",
            "Speko-Attempt-ID": "att_9",
            "Speko-Usage-Characters": "5",
        },
    )
    result = speko.synthesize(
        "Hello", audio={"encoding": "pcm_s16le", "sample_rate_hz": 24000, "channels": 1}
    )
    assert result.audio == b"\x01\x02\x03\x04"
    assert (result.provider, result.model, result.region) == ("cartesia", "sonic-3", "eu-west-1")
    assert (result.request_id, result.attempt_id, result.characters) == ("req_9", "att_9", 5)


@respx.mock
def test_transcribe_refuses_non_wav_before_any_request(speko):
    route = respx.post(f"{ROUTER}/v1/stt/transcriptions")
    with pytest.raises(SpekoConfigError):
        speko.transcribe(b"\xff\xfb\x90\x00")
    assert route.call_count == 0


def test_refuses_a_key_without_the_prefix():
    with pytest.raises(SpekoConfigError):
        Speko(api_key="sk_live_abc", base_url=BASE)


@respx.mock
def test_cell_and_router_hosts_get_the_same_key(speko):
    agents = respx.get(f"{BASE}/v1/agents").respond(json=[])
    llm = respx.post(f"{ROUTER}/v1/llm/responses").respond(json=LLM_RESPONSE)
    speko.agents.list()
    speko.complete(**PARAMS)
    for route in (agents, llm):
        assert route.calls.last.request.headers["authorization"] == "Bearer sk_speko_test"


@respx.mock
def test_missing_hosts_raise_and_send_nothing(monkeypatch):
    monkeypatch.delenv("SPEKO_API_URL", raising=False)
    monkeypatch.delenv("SPEKO_ROUTER_URL", raising=False)
    client = Speko(api_key="sk_speko_test")
    with pytest.raises(SpekoConfigError, match="SPEKO_API_URL"):
        client.agents.list()
    with pytest.raises(SpekoConfigError, match="SPEKO_ROUTER_URL"):
        client.complete(**PARAMS)
    assert respx.calls.call_count == 0
    client.close()


@respx.mock
async def test_async_missing_host_raises(monkeypatch):
    monkeypatch.delenv("SPEKO_API_URL", raising=False)
    client = AsyncSpeko(api_key="sk_speko_test", router_url=ROUTER)
    with pytest.raises(SpekoConfigError, match="SPEKO_API_URL"):
        await client.agents.list()
    await client.close()


@respx.mock
def test_hosts_from_the_environment(monkeypatch):
    monkeypatch.setenv("SPEKO_API_URL", "https://env-api.test")
    monkeypatch.setenv("SPEKO_ROUTER_URL", "https://env-router.test")
    agents = respx.get("https://env-api.test/v1/agents").respond(json=[])
    llm = respx.post("https://env-router.test/v1/llm/responses").respond(json=LLM_RESPONSE)
    client = Speko(api_key="sk_speko_test")
    client.agents.list()
    client.complete(**PARAMS)
    assert agents.call_count == 1 and llm.call_count == 1
    client.close()


# --- routing, closed bodies, cut streams, hosts ---------------------------


def test_routing_sends_only_the_chosen_mode_fields():
    from spekoai.router import routing_wire

    assert routing_wire({"mode": "auto", "objective": "cost", "provider": "x", "model": "y"}) == {
        "mode": "auto",
        "objective": "cost",
    }
    assert routing_wire(
        {"mode": "explicit", "provider": "openai", "model": "gpt-4.1", "objective": "cost"}
    ) == {"mode": "explicit", "provider": "openai", "model": "gpt-4.1"}


def test_routing_without_mode_or_explicit_without_model_is_refused():
    from pydantic import ValidationError

    from spekoai.router import routing_wire

    with pytest.raises(ValidationError):
        routing_wire({"objective": "cost"})
    with pytest.raises(ValidationError):
        routing_wire({"mode": "explicit", "provider": "openai"})
    with pytest.raises(ValidationError):
        routing_wire({"mode": "explicit", "model": "gpt-5.2"})
    with pytest.raises(ValidationError):
        routing_wire({"mode": "Auto"})
    with pytest.raises(ValidationError):
        routing_wire({"mode": "explicit", "provider": " ", "model": "openai/gpt-5.2"})
    assert routing_wire({"mode": "explicit", "model": "openai/gpt-5.2"}) == {
        "mode": "explicit",
        "model": "openai/gpt-5.2",
    }


@respx.mock
def test_complete_projects_tools_and_routing(speko):
    route = respx.post(f"{ROUTER}/v1/llm/responses").respond(json=LLM_RESPONSE)
    speko.complete(
        **PARAMS,
        routing={"mode": "auto", "objective": "latency", "model": "stray"},
        tools=[{"name": "lookup", "parameters": {"type": "object"}, "strict": True}],
    )
    body = json.loads(route.calls.last.request.content)
    assert body["routing"] == {"mode": "auto", "objective": "latency"}
    assert body["tools"] == [{"name": "lookup", "parameters": {"type": "object"}}]


@respx.mock
def test_transcribe_sends_audio_as_octet_stream(speko):
    from tests.fixtures.router import TRANSCRIPTION, empty_wav

    route = respx.post(f"{ROUTER}/v1/stt/transcriptions").respond(json=TRANSCRIPTION)
    speko.transcribe(empty_wav(), language="en")
    raw = route.calls.last.request.content
    audio_part = raw[raw.index(b'name="audio"') :]
    assert b"Content-Type: application/octet-stream" in audio_part


@respx.mock
def test_complete_stream_treats_a_cut_final_frame_as_truncated(speko):
    body = sse(LLM_STREAM)
    cut = body[: body.rindex("\n\n")]  # the last frame lost its blank line
    respx.post(f"{ROUTER}/v1/llm/responses").mock(return_value=stream_body(cut))
    with pytest.raises(SpekoApiError) as exc:
        list(speko.complete_stream(**PARAMS))
    assert exc.value.code == "STREAM_TRUNCATED"


@respx.mock
def test_complete_stream_refuses_a_completed_event_without_usage(speko):
    frames = [*LLM_STREAM[:-1], {"event": "response.completed", "data": {"stop_reason": "stop"}}]
    respx.post(f"{ROUTER}/v1/llm/responses").mock(return_value=stream_body(sse(frames)))
    with pytest.raises(SpekoApiError) as exc:
        list(speko.complete_stream(**PARAMS))
    assert exc.value.code == "STREAM_TRUNCATED"


@respx.mock
def test_complete_stream_refuses_non_object_data(speko):
    body = "event: response.text.delta\ndata: not json\n\n"
    respx.post(f"{ROUTER}/v1/llm/responses").mock(return_value=stream_body(body))
    with pytest.raises(SpekoApiError) as exc:
        list(speko.complete_stream(**PARAMS))
    assert exc.value.code == "STREAM_MALFORMED"


@pytest.mark.parametrize("host", ["/v1", "api.speko.test", "ftp://api.speko.test"])
def test_a_host_that_is_not_an_absolute_http_url_is_refused(host):
    with pytest.raises(SpekoConfigError):
        Speko(api_key="sk_speko_test", base_url=host, router_url=ROUTER)
    with pytest.raises(SpekoConfigError):
        Speko(api_key="sk_speko_test", base_url=BASE, router_url=host)


@respx.mock
def test_complete_projects_input_items_and_response_format(speko):
    route = respx.post(f"{ROUTER}/v1/llm/responses").respond(json=LLM_RESPONSE)
    speko.complete(
        input=[
            {"type": "message", "role": "user", "name": "x",
             "content": [{"type": "text", "text": "Hi", "cache": True}]},
            {"type": "function_call", "call_id": "c1", "name": "f", "arguments": "{}", "id": "s"},
            {"type": "function_result", "call_id": "c1", "result": "ok", "is_error": True},
        ],
        max_output_tokens=64,
        response_format={"type": "json_schema", "name": "out", "schema": {"type": "object"}, "x": 1},
    )
    body = json.loads(route.calls.last.request.content)
    assert body["input"] == [
        {"type": "message", "role": "user", "content": [{"type": "text", "text": "Hi"}]},
        {"type": "function_call", "call_id": "c1", "name": "f", "arguments": "{}"},
        {"type": "function_result", "call_id": "c1", "result": "ok"},
    ]
    assert body["response_format"] == {
        "type": "json_schema",
        "name": "out",
        "schema": {"type": "object"},
    }


@respx.mock
def test_complete_stream_refuses_an_unknown_stop_reason(speko):
    frames = [
        *LLM_STREAM[:-1],
        {"event": "response.completed", "data": {"stop_reason": "done", "usage": {}}},
    ]
    respx.post(f"{ROUTER}/v1/llm/responses").mock(return_value=stream_body(sse(frames)))
    with pytest.raises(SpekoApiError) as exc:
        list(speko.complete_stream(**PARAMS))
    assert exc.value.code == "STREAM_TRUNCATED"


def test_a_host_without_an_authority_is_refused():
    with pytest.raises(SpekoConfigError):
        Speko(api_key="sk_speko_test", base_url=BASE, router_url="https:router.test")


@respx.mock
def test_an_empty_routing_object_is_refused_before_any_request(speko):
    from pydantic import ValidationError

    from tests.fixtures.router import empty_wav

    route = respx.post(url__startswith=ROUTER).respond(json={})
    with pytest.raises(ValidationError):
        speko.complete(**PARAMS, routing={})
    with pytest.raises(ValidationError):
        speko.synthesize(
            "Hi",
            audio={"encoding": "pcm_s16le", "sample_rate_hz": 24000, "channels": 1},
            routing={},
        )
    with pytest.raises(ValidationError):
        speko.transcribe(empty_wav(), routing={})
    assert not route.called


@respx.mock
def test_a_connection_cut_mid_stream_reads_as_truncated(speko):
    def cut(request):
        def body():
            yield sse(LLM_STREAM[:2]).encode()
            raise httpx.RemoteProtocolError("peer closed connection")

        return httpx.Response(200, stream=_Gen(body()))

    respx.post(f"{ROUTER}/v1/llm/responses").mock(side_effect=cut)
    with pytest.raises(SpekoApiError) as exc:
        list(speko.complete_stream(**PARAMS))
    assert exc.value.code == "STREAM_TRUNCATED"
    assert isinstance(exc.value.__cause__, httpx.RemoteProtocolError)


class _Gen(httpx.SyncByteStream):
    def __init__(self, gen):
        self._gen = gen

    def __iter__(self):
        yield from self._gen


def test_a_host_with_user_info_is_refused():
    with pytest.raises(SpekoConfigError) as exc:
        Speko(api_key="sk_speko_test", base_url="https://user:pw@api.test", router_url=ROUTER)
    assert "pw" not in str(exc.value)


@respx.mock
async def test_async_refuses_empty_routing_and_reads_a_cut_stream_as_truncated(aspeko):
    from pydantic import ValidationError

    route = respx.post(url__startswith=ROUTER).respond(json={})
    with pytest.raises(ValidationError):
        await aspeko.complete(**PARAMS, routing={})
    assert not route.called

    class _AsyncGen(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield sse(LLM_STREAM[:2]).encode()
            raise httpx.RemoteProtocolError("peer closed connection")

    respx.post(f"{ROUTER}/v1/llm/responses").mock(
        return_value=httpx.Response(200, stream=_AsyncGen())
    )
    with pytest.raises(SpekoApiError) as exc:
        async for _ in aspeko.complete_stream(**PARAMS):
            pass
    assert exc.value.code == "STREAM_TRUNCATED"
    assert isinstance(exc.value.__cause__, httpx.RemoteProtocolError)

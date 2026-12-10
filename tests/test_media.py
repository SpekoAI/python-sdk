import json

import httpx
import pytest

from spekoai import AsyncSpeko, PipelineConstraints, Speko
from spekoai.errors import SpekoApiError
from spekoai.router import AsyncRouterCalls, RouterCalls, transcribe_parts


def test_native_file_options():
    request, _ = transcribe_parts(
        b"RIFFxxxxWAVE", routing=None, language="en",
        keywords=["Speko"], word_timestamps=True, diarization=False,
    )
    assert json.loads(request[1][1]) == {
        "language": "en",
        "options": {"keywords": ["Speko"], "word_timestamps": True, "diarization": False},
    }


class SpeechBody(httpx.SyncByteStream, httpx.AsyncByteStream):
    closed = False

    def __iter__(self):
        yield b"first"
        pytest.fail("read ahead")

    async def __aiter__(self):
        yield b"first"
        pytest.fail("read ahead")

    def close(self):
        self.closed = True

    async def aclose(self):
        self.close()


AUDIO = {"encoding": "pcm_s16le", "sample_rate_hz": 24000, "channels": 1}
OPTIONS = {"audio": AUDIO, "routing": None, "language": None, "voice": None, "provider_options": None}


def make_transport(body):
    def handle(request):
        assert request.url.path == "/v1/tts/speech"
        assert request.headers["idempotency-key"] == "speech-test"
        return httpx.Response(200, stream=body, headers={"speko-provider": "cartesia"})
    return httpx.MockTransport(handle)


def test_sync_speech_chunks_and_cleanup():
    body = SpeechBody()
    with httpx.Client(base_url="https://router.test", transport=make_transport(body)) as client:
        with RouterCalls(client).synthesize_stream("Hi", idempotency_key="speech-test", **OPTIONS) as stream:
            assert stream.provider == "cartesia"
            assert next(iter(stream)) == b"first"
    assert body.closed


@pytest.mark.asyncio
async def test_async_speech_chunks_and_cleanup():
    body = SpeechBody()
    async with httpx.AsyncClient(base_url="https://router.test", transport=make_transport(body)) as client:
        async with await AsyncRouterCalls(client).synthesize_stream("Hi", idempotency_key="speech-test", **OPTIONS) as stream:
            assert stream.provider == "cartesia"
            assert await stream.__aiter__().__anext__() == b"first"
    assert body.closed


def test_file_transcription_events_keep_raw_audio():
    audio = b"compressed-audio"

    def handle(request):
        assert request.url.path == "/v1/transcribe"
        assert request.content == audio
        assert json.loads(request.headers["x-speko-intent"]) == {"language": "en"}
        return httpx.Response(
            200, text='event: meta\ndata: {"provider":"deepgram","model":"nova-3"}\n\n'
            'event: transcript\ndata: {"text":"hello","isFinal":true}\n\n'
            'event: done\ndata: {"provider":"deepgram","model":"nova-3","text":"hello"}\n\n'
        )

    with httpx.Client(base_url="https://router.test", transport=httpx.MockTransport(handle)) as transport:
        router = RouterCalls(transport)
        stream = router.transcribe_stream(
            audio, language="en", optimize_for=None, content_type="audio/mpeg",
            constraints=None, keywords=None, word_timestamps=False,
        )
        assert [event.type for event in stream] == ["meta", "transcript", "done"]


def tool_response(request):
    assert request.url.path == "/v1/agents/agent_1/tools"
    assert request.url.params["available"] == "1"
    return httpx.Response(200, json=[
        {"name": "echo", "source": {"kind": "inline"}},
        {"name": "search", "source": {"kind": "mcp"}, "parameters": {"type": "object"}},
    ])


def assert_allowlist(request):
    assert json.loads(request.headers["x-speko-constraints"]) == {
        "allowedProviders": {"stt": ["deepgram"]},
    }


def test_public_sync_tool_projection_and_stream_error(monkeypatch):
    def handle(request):
        assert_allowlist(request)
        return httpx.Response(200, text='event: error\ndata: {"error":{"code":"unavailable","message":"Down"}}\n\n')

    api = httpx.Client(base_url="https://api.test", transport=httpx.MockTransport(tool_response))
    router = httpx.Client(base_url="https://router.test", transport=httpx.MockTransport(handle))
    monkeypatch.setattr("spekoai.client._http_client", lambda url, *_: api if url == "https://api.test" else router)
    with Speko(api_key="sk_speko_test", base_url="https://api.test", router_url="https://router.test") as client:
        assert [tool.name for tool in client.agents.tools.list_chat_tools("agent_1", available=True)] == ["echo", "search"]
        stream = client.transcribe_stream(b"audio", language="en", constraints={"allowed_providers": {"stt": ["deepgram"]}})
        with pytest.raises(SpekoApiError) as error:
            next(stream)
        assert error.value.code == "unavailable"


@pytest.mark.asyncio
async def test_public_async_tool_projection_and_truncated_stream(monkeypatch):
    class CutBody(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'event: meta\ndata: {"provider":"deepgram","model":"nova-3"}\n\n'
            raise httpx.ReadError("connection reset")

    def handle(request):
        assert_allowlist(request)
        return httpx.Response(200, stream=CutBody())

    api = httpx.AsyncClient(base_url="https://api.test", transport=httpx.MockTransport(tool_response))
    router = httpx.AsyncClient(base_url="https://router.test", transport=httpx.MockTransport(handle))
    monkeypatch.setattr("spekoai.client._async_http_client", lambda url, *_: api if url == "https://api.test" else router)
    async with AsyncSpeko(api_key="sk_speko_test", base_url="https://api.test", router_url="https://router.test") as client:
        tools = await client.agents.tools.list_chat_tools("agent_1", available=True)
        assert tools[1].model_dump(exclude_none=True) == {"name": "search", "parameters": {"type": "object"}}
        stream = client.transcribe_stream(
            b"audio", language="en", constraints=PipelineConstraints(allowed_providers={"stt": ["deepgram"]}),
        )
        assert (await stream.__anext__()).type == "meta"
        with pytest.raises(SpekoApiError) as error:
            await stream.__anext__()
        assert error.value.code == "STREAM_TRUNCATED"

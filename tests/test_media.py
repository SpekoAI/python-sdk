import json

import httpx
import pytest

from spekoai.router import AsyncRouterCalls, RouterCalls, transcribe_parts


def test_native_file_options():
    request, _ = transcribe_parts(
        b"RIFFxxxxWAVE", routing=None, language="en",
        keywords=["Speko"], word_timestamps=True, diarization=True,
    )
    assert json.loads(request[1][1]) == {
        "language": "en",
        "options": {"keywords": ["Speko"], "word_timestamps": True, "diarization": True},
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

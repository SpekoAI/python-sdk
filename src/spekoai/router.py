"""Speech and LLM calls on the router host.

The router admits each request against the key's organization, picks a
provider and bills it. Wire shapes follow SpekoAI/gateway relayapi/openapi.json.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Generator, Iterator
from typing import Any, Optional, Union

import httpx
from pydantic import BaseModel

from spekoai._http import (
    aiter_sse,
    araise_for_status_streamed,
    iter_sse,
    parse_error,
    raise_for_status,
    raise_for_status_streamed,
)
from spekoai.errors import SpekoApiError, SpekoConfigError
from spekoai.models import (
    AudioConfig,
    CompleteResult,
    CompleteStreamEvent,
    FunctionCallItem,
    FunctionResultItem,
    FunctionTool,
    MessageItem,
    PipelineConstraints,
    ProviderOptions,
    ResponseFormat,
    Routing,
    SynthesizeResult,
    TranscribeResult,
    TranscribeStreamDone,
    TranscribeStreamEvent,
    TranscribeStreamMeta,
    TranscribeStreamTranscript,
)

STREAM_EVENTS = frozenset(
    {
        "response.created",
        "response.item.added",
        "response.text.delta",
        "response.function_call_arguments.delta",
        "response.item.completed",
        "response.completed",
    }
)

RoutingInput = Union[Routing, dict[str, Any], None]
ConstraintsInput = Union[PipelineConstraints, dict[str, Any], None]
AudioInput = Union[AudioConfig, dict[str, Any]]
ItemInput = Union[BaseModel, dict[str, Any]]
ToolInput = Union[FunctionTool, dict[str, Any]]
ResponseFormatInput = Union[ResponseFormat, dict[str, Any], None]


def is_wav(audio: bytes) -> bool:
    """A RIFF/WAVE header: bytes 0-3 RIFF, 8-11 WAVE."""
    return len(audio) >= 12 and audio[0:4] == b"RIFF" and audio[8:12] == b"WAVE"


def _dump(value: Union[BaseModel, dict[str, Any]]) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(by_alias=True, exclude_none=True)
    return value


ROUTING_ARMS = {
    "auto": ("objective", "allow_providers", "deny_providers"),
    "explicit": ("provider", "model"),
}
STOP_REASONS = frozenset({"stop", "max_output_tokens", "tool_call"})


def routing_wire(routing: Union[Routing, dict[str, Any]]) -> dict[str, Any]:
    """The chosen routing mode's fields only: the router rejects a field of the
    other mode, and a routing without mode."""
    value = Routing.model_validate(routing) if isinstance(routing, dict) else routing
    dumped = value.model_dump(exclude_none=True)
    return {"mode": value.mode, **{k: dumped[k] for k in ROUTING_ARMS[value.mode] if k in dumped}}


_ITEM_MODELS: dict[str, type[BaseModel]] = {
    "message": MessageItem,
    "function_call": FunctionCallItem,
    "function_result": FunctionResultItem,
}


def _input_item_wire(item: ItemInput) -> dict[str, Any]:
    """An input item's own fields only: every item arm is a closed object."""
    kind = item.get("type") if isinstance(item, dict) else getattr(item, "type", None)
    model = _ITEM_MODELS.get(kind) if isinstance(kind, str) else None
    if model is None:
        raise SpekoConfigError(f"Speko: unknown input item type {kind!r}")
    value = model.model_validate(item if isinstance(item, dict) else item.model_dump())
    return value.model_dump(by_alias=True, exclude_none=True)


def _tool_wire(tool: ToolInput) -> dict[str, Any]:
    """FunctionTool's fields only: the router's tool object is closed."""
    value = FunctionTool.model_validate(tool) if isinstance(tool, dict) else tool
    return value.model_dump(exclude_none=True)


def idempotency_headers(key: Optional[str]) -> dict[str, str]:
    """The router requires an Idempotency-Key on every POST. Pass your own to
    make a retry of the same request safe; the router refuses a second run of
    a key it has seen."""
    return {"Idempotency-Key": key or str(uuid.uuid4())}


def transcribe_parts(
    audio: bytes,
    *,
    routing: RoutingInput,
    language: Optional[str],
    keywords: Optional[list[str]] = None,
    word_timestamps: Optional[bool] = None,
    diarization: Optional[bool] = None,
) -> list[tuple[str, tuple[str, bytes, str]]]:
    if not is_wav(audio):
        raise SpekoConfigError(
            "Speko: transcribe takes a PCM16 WAV clip (RIFF/WAVE). "
            "Convert other formats before sending."
        )
    request: dict[str, Any] = {}
    if routing is not None:
        request["routing"] = routing_wire(routing)
    if language:
        request["language"] = language
    options: dict[str, Any] = {}
    if keywords:
        options["keywords"] = keywords
    if word_timestamps is not None:
        options["word_timestamps"] = word_timestamps
    if diarization is not None:
        options["diarization"] = diarization
    if options:
        request["options"] = options
    # Part order matters: the router hashes request, then audio.
    return [
        ("request", ("request.json", json.dumps(request).encode(), "application/json")),
        ("audio", ("audio.wav", bytes(audio), "application/octet-stream")),
    ]


def transcribe_stream_headers(
    *,
    language: str,
    optimize_for: Optional[str],
    content_type: str,
    constraints: ConstraintsInput,
    keywords: Optional[list[str]],
    word_timestamps: bool,
) -> dict[str, str]:
    intent = {"language": language}
    if optimize_for is not None:
        intent["optimizeFor"] = optimize_for
    headers = {
        "Accept": "text/event-stream", "Content-Type": content_type,
        "X-Speko-Intent": json.dumps(intent),
    }
    if constraints is not None:
        parsed = PipelineConstraints.model_validate(constraints)
        headers["X-Speko-Constraints"] = json.dumps(parsed.model_dump(by_alias=True, exclude_none=True))
    if keywords or word_timestamps:
        headers["X-Speko-Stt-Options"] = json.dumps(
            {"keywords": keywords or [], "wordTimestamps": word_timestamps}
        )
    return headers


def _transcription_stream_truncated() -> SpekoApiError:
    return SpekoApiError("Transcription stream ended without done", 0, "STREAM_TRUNCATED")

def _transcription_event(event: str, data: Any) -> Optional[TranscribeStreamEvent]:
    if event == "error":
        message, code, details = parse_error(data, "Transcription stream failed")
        raise SpekoApiError(message, 0, code, **details)
    if event == "meta":
        return TranscribeStreamMeta.model_validate(data)
    if event == "transcript":
        return TranscribeStreamTranscript.model_validate(data)
    if event == "done":
        return TranscribeStreamDone.model_validate(data)
    return None


def synthesize_body(
    text: str,
    *,
    audio: AudioInput,
    routing: RoutingInput,
    voice: Optional[str],
    language: Optional[str],
    provider_options: Optional[ProviderOptions],
) -> dict[str, Any]:
    audio_config = AudioConfig.model_validate(audio) if isinstance(audio, dict) else audio
    body: dict[str, Any] = {"input": text, "audio": audio_config.model_dump(exclude_none=True)}
    if routing is not None:
        body["routing"] = routing_wire(routing)
    if voice:
        body["voice"] = voice
    if language:
        body["language"] = language
    if provider_options:
        body["options"] = {"provider_options": provider_options}
    return body


def _speech_metadata(resp: httpx.Response) -> dict[str, Any]:
    characters = resp.headers.get("speko-usage-characters")
    return {
        "content_type": resp.headers.get("content-type"),
        "provider": resp.headers.get("speko-provider"),
        "model": resp.headers.get("speko-model"),
        "region": resp.headers.get("speko-region"),
        "request_id": resp.headers.get("speko-request-id"),
        "attempt_id": resp.headers.get("speko-attempt-id"),
        "characters": int(characters) if characters and characters.isascii() and characters.isdigit() else None,
    }


def synthesize_result(resp: httpx.Response) -> SynthesizeResult:
    return SynthesizeResult(audio=resp.content, **_speech_metadata(resp))


class _SpeechStream:
    def __init__(self, response: httpx.Response) -> None:
        self._response = response
        meta = _speech_metadata(response)
        self.content_type: Optional[str] = meta["content_type"]
        self.provider: Optional[str] = meta["provider"]
        self.model: Optional[str] = meta["model"]
        self.region: Optional[str] = meta["region"]
        self.request_id: Optional[str] = meta["request_id"]
        self.attempt_id: Optional[str] = meta["attempt_id"]
        self.characters: Optional[int] = meta["characters"]


class SynthesizeStream(_SpeechStream):
    """Raw audio chunks and metadata. Close or use a context manager if stopping early."""

    def __iter__(self) -> Iterator[bytes]:
        try:
            yield from self._response.iter_bytes()
        finally:
            self.close()

    def read(self) -> bytes:
        return b"".join(self)

    def close(self) -> None:
        self._response.close()

    def __enter__(self) -> SynthesizeStream:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


class AsyncSynthesizeStream(_SpeechStream):
    """Async audio chunks and metadata. Use an async context manager if stopping early."""

    async def __aiter__(self) -> AsyncIterator[bytes]:
        try:
            async for chunk in self._response.aiter_bytes():
                yield chunk
        finally:
            await self.aclose()

    async def read(self) -> bytes:
        return b"".join([chunk async for chunk in self])

    async def aclose(self) -> None:
        await self._response.aclose()

    async def __aenter__(self) -> AsyncSynthesizeStream:
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.aclose()


def complete_body(
    *,
    input: list[ItemInput],
    max_output_tokens: int,
    routing: RoutingInput,
    tools: Optional[list[ToolInput]],
    response_format: ResponseFormatInput,
    temperature: Optional[float],
    top_p: Optional[float],
    stream: bool,
) -> dict[str, Any]:
    body: dict[str, Any] = {
        "input": [_input_item_wire(item) for item in input],
        "max_output_tokens": max_output_tokens,
        "stream": stream,
    }
    if routing is not None:
        body["routing"] = routing_wire(routing)
    if tools:
        body["tools"] = [_tool_wire(tool) for tool in tools]
    if response_format:
        fmt = (
            ResponseFormat.model_validate(response_format)
            if isinstance(response_format, dict)
            else response_format
        )
        # The schema itself is the caller's JSON Schema and is sent as is.
        body["response_format"] = fmt.model_dump(by_alias=True, exclude_none=True)
    if temperature is not None:
        body["temperature"] = temperature
    if top_p is not None:
        body["top_p"] = top_p
    return body


def _stream_event(event: str, data: Any) -> Optional[CompleteStreamEvent]:
    if event == "error":
        message, code, details = parse_error(data, "Stream failed")
        raise SpekoApiError(message, 0, code, **details)
    if event not in STREAM_EVENTS:
        return None
    if not isinstance(data, dict):
        raise SpekoApiError(
            f"The response stream sent a malformed {event} event", 0, "STREAM_MALFORMED"
        )
    if event == "response.completed" and (
        not isinstance(data.get("stop_reason"), str)
        or data["stop_reason"] not in STOP_REASONS
        or not isinstance(data.get("usage"), dict)
    ):
        # A completed event without its stop reason and usage is a cut stream.
        raise _truncated()
    return CompleteStreamEvent.model_validate({**data, "type": event})


def _truncated() -> SpekoApiError:
    return SpekoApiError(
        "The response stream ended without response.completed", 0, "STREAM_TRUNCATED"
    )


# A connection dropped mid-body (a chunked response cut short, a reset) is the
# same truncation as a clean early EOF: the terminal event never arrived.
_CUT_STREAM = (httpx.RemoteProtocolError, httpx.ReadError)


class RouterCalls:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def transcribe(
        self, audio: bytes, *, idempotency_key: Optional[str], **kw: Any
    ) -> TranscribeResult:
        parts = transcribe_parts(audio, **kw)
        resp = self._client.post(
            "/v1/stt/transcriptions", files=parts, headers=idempotency_headers(idempotency_key)
        )
        raise_for_status(resp)
        return TranscribeResult.model_validate(resp.json())

    def transcribe_stream(self, audio: bytes, **kw: Any) -> Generator[TranscribeStreamEvent, None, None]:
        headers = transcribe_stream_headers(**kw)
        done = None
        with self._client.stream("POST", "/v1/transcribe", content=audio, headers=headers) as resp:
            raise_for_status_streamed(resp)
            try:
                for event, data in iter_sse(resp.iter_text()):
                    item = _transcription_event(event, data)
                    if isinstance(item, TranscribeStreamDone):
                        done = item
                        break
                    if item is not None:
                        yield item
            except _CUT_STREAM as err:
                raise _transcription_stream_truncated() from err
        if done is None:
            raise _transcription_stream_truncated()
        yield done

    def synthesize(
        self, text: str, *, idempotency_key: Optional[str], **kw: Any
    ) -> SynthesizeResult:
        resp = self._client.post(
            "/v1/tts/speech",
            json=synthesize_body(text, **kw),
            headers=idempotency_headers(idempotency_key),
        )
        raise_for_status(resp)
        return synthesize_result(resp)

    def synthesize_stream(
        self, text: str, *, idempotency_key: Optional[str], **kw: Any
    ) -> SynthesizeStream:
        request = self._client.build_request(
            "POST", "/v1/tts/speech",
            json=synthesize_body(text, **kw),
            headers=idempotency_headers(idempotency_key),
        )
        resp = self._client.send(request, stream=True)
        try:
            raise_for_status_streamed(resp)
            return SynthesizeStream(resp)
        except BaseException:
            resp.close()
            raise

    def complete(self, *, idempotency_key: Optional[str], **kw: Any) -> CompleteResult:
        resp = self._client.post(
            "/v1/llm/responses",
            json=complete_body(stream=False, **kw),
            headers=idempotency_headers(idempotency_key),
        )
        raise_for_status(resp)
        return CompleteResult.model_validate(resp.json())

    def complete_stream(
        self, *, idempotency_key: Optional[str], **kw: Any
    ) -> Iterator[CompleteStreamEvent]:
        headers = {**idempotency_headers(idempotency_key), "Accept": "text/event-stream"}
        with self._client.stream(
            "POST", "/v1/llm/responses", json=complete_body(stream=True, **kw), headers=headers
        ) as resp:
            raise_for_status_streamed(resp)
            try:
                for event, data in iter_sse(resp.iter_text()):
                    parsed = _stream_event(event, data)
                    if parsed is None:
                        continue
                    yield parsed
                    if parsed.type == "response.completed":
                        return
            except _CUT_STREAM as err:
                raise _truncated() from err
        raise _truncated()


class AsyncRouterCalls:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def transcribe(
        self, audio: bytes, *, idempotency_key: Optional[str], **kw: Any
    ) -> TranscribeResult:
        parts = transcribe_parts(audio, **kw)
        resp = await self._client.post(
            "/v1/stt/transcriptions", files=parts, headers=idempotency_headers(idempotency_key)
        )
        raise_for_status(resp)
        return TranscribeResult.model_validate(resp.json())

    async def transcribe_stream(self, audio: bytes, **kw: Any) -> AsyncGenerator[TranscribeStreamEvent, None]:
        headers = transcribe_stream_headers(**kw)
        done = None
        async with self._client.stream("POST", "/v1/transcribe", content=audio, headers=headers) as resp:
            await araise_for_status_streamed(resp)
            try:
                async for event, data in aiter_sse(resp.aiter_text()):
                    item = _transcription_event(event, data)
                    if isinstance(item, TranscribeStreamDone):
                        done = item
                        break
                    if item is not None:
                        yield item
            except _CUT_STREAM as err:
                raise _transcription_stream_truncated() from err
        if done is None:
            raise _transcription_stream_truncated()
        yield done

    async def synthesize(
        self, text: str, *, idempotency_key: Optional[str], **kw: Any
    ) -> SynthesizeResult:
        resp = await self._client.post(
            "/v1/tts/speech",
            json=synthesize_body(text, **kw),
            headers=idempotency_headers(idempotency_key),
        )
        raise_for_status(resp)
        return synthesize_result(resp)

    async def synthesize_stream(
        self, text: str, *, idempotency_key: Optional[str], **kw: Any
    ) -> AsyncSynthesizeStream:
        request = self._client.build_request(
            "POST", "/v1/tts/speech",
            json=synthesize_body(text, **kw),
            headers=idempotency_headers(idempotency_key),
        )
        resp = await self._client.send(request, stream=True)
        try:
            await araise_for_status_streamed(resp)
            return AsyncSynthesizeStream(resp)
        except BaseException:
            await resp.aclose()
            raise

    async def complete(self, *, idempotency_key: Optional[str], **kw: Any) -> CompleteResult:
        resp = await self._client.post(
            "/v1/llm/responses",
            json=complete_body(stream=False, **kw),
            headers=idempotency_headers(idempotency_key),
        )
        raise_for_status(resp)
        return CompleteResult.model_validate(resp.json())

    async def complete_stream(
        self, *, idempotency_key: Optional[str], **kw: Any
    ) -> AsyncIterator[CompleteStreamEvent]:
        headers = {**idempotency_headers(idempotency_key), "Accept": "text/event-stream"}
        async with self._client.stream(
            "POST", "/v1/llm/responses", json=complete_body(stream=True, **kw), headers=headers
        ) as resp:
            await araise_for_status_streamed(resp)
            try:
                async for event, data in aiter_sse(resp.aiter_text()):
                    parsed = _stream_event(event, data)
                    if parsed is None:
                        continue
                    yield parsed
                    if parsed.type == "response.completed":
                        return
            except _CUT_STREAM as err:
                raise _truncated() from err
        raise _truncated()

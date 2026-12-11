"""Speko client — sync and async.

Two hosts, one key. Platform resources (agents, calls, numbers, SMS, ...) go
to the organization's API host, base_url. Speech and LLM calls (transcribe,
synthesize, complete, complete_stream) go to the router, router_url. Neither
has a default: pass each, or set SPEKO_API_URL and SPEKO_ROUTER_URL.
"""

from __future__ import annotations

import os
from collections.abc import AsyncGenerator, AsyncIterator, Generator, Iterator, Sequence
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

from spekoai._user_agent import USER_AGENT
from spekoai.errors import SpekoConfigError
from spekoai.models import (
    CompleteResult,
    CompleteStreamEvent,
    ProviderOptions,
    SynthesizeResult,
    TranscribeResult,
    TranscribeStreamEvent,
    OptimizeFor,
)
from spekoai.realtime import AsyncRealtimeSession, RealtimeProvider, connect_realtime
from spekoai.resources import (
    AgentsResource,
    AsyncAgentsResource,
    AsyncCallbacksResource,
    AsyncCallsResource,
    AsyncCreditsResource,
    AsyncKnowledgeBasesResource,
    AsyncPhoneNumbersResource,
    AsyncSessionsResource,
    AsyncSmsResource,
    AsyncUsageResource,
    AsyncVoiceResource,
    AsyncVoicesResource,
    AsyncWebhooksResource,
    CallbacksResource,
    CallsResource,
    CreditsResource,
    KnowledgeBasesResource,
    PhoneNumbersResource,
    SessionsResource,
    SmsResource,
    UsageResource,
    VoiceResource,
    VoicesResource,
    WebhooksResource,
)
from spekoai.router import (
    AsyncSynthesizeStream,
    SynthesizeStream,
    AsyncRouterCalls,
    AudioInput,
    ConstraintsInput,
    ItemInput,
    ResponseFormatInput,
    RouterCalls,
    RoutingInput,
    ToolInput,
)

DEFAULT_TIMEOUT = 30.0
KEY_PREFIX = "sk_speko_"
MISSING_API_HOST = (
    "Speko: no API host. Pass base_url to Speko(...) or set SPEKO_API_URL "
    "to your organization's API URL."
)
MISSING_ROUTER_HOST = (
    "Speko: no router host. Pass router_url to Speko(...) or set SPEKO_ROUTER_URL; "
    "transcribe, synthesize and complete run on the router."
)
# Requests on a client with no host go to this placeholder, where the
# transport refuses them before anything is sent.
_UNSET_HOST = "http://speko-host-not-set.invalid"


def _env(name: str) -> Optional[str]:
    value = os.environ.get(name)
    return value or None


def _check_key(api_key: str) -> None:
    if not api_key:
        raise SpekoConfigError("Speko: api_key is required.")
    if not api_key.startswith(KEY_PREFIX):
        raise SpekoConfigError(
            f'Speko: api_key must start with "{KEY_PREFIX}". Keys of other formats are '
            "refused by the platform; create a new key in the dashboard."
        )


def _default_headers(api_key: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {api_key}",
        "User-Agent": USER_AGENT,
    }


class _MissingHost(httpx.BaseTransport):
    def __init__(self, message: str) -> None:
        self._message = message

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        raise SpekoConfigError(self._message)


class _AsyncMissingHost(httpx.AsyncBaseTransport):
    def __init__(self, message: str) -> None:
        self._message = message

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        raise SpekoConfigError(self._message)


def _checked_host(host: str) -> str:
    """Only an absolute http(s) URL: anything else would send the key to the
    wrong place or fail on the first call with an unclear error."""
    parsed = urlparse(host)
    # No user:password@ either: httpx would turn it into Basic auth and drop
    # the bearer key header. The message does not echo the value.
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise SpekoConfigError(
            "Speko: the host must be an absolute http(s) URL such as https://api.example.com, "
            "without user info."
        )
    return host.rstrip("/")


def _http_client(
    host: Optional[str], api_key: str, timeout: float, missing: str
) -> httpx.Client:
    if host:
        return httpx.Client(
            base_url=_checked_host(host), timeout=timeout, headers=_default_headers(api_key)
        )
    return httpx.Client(
        base_url=_UNSET_HOST, timeout=timeout, headers=_default_headers(api_key),
        transport=_MissingHost(missing),
    )


def _async_http_client(
    host: Optional[str], api_key: str, timeout: float, missing: str
) -> httpx.AsyncClient:
    if host:
        return httpx.AsyncClient(
            base_url=_checked_host(host), timeout=timeout, headers=_default_headers(api_key)
        )
    return httpx.AsyncClient(
        base_url=_UNSET_HOST, timeout=timeout, headers=_default_headers(api_key),
        transport=_AsyncMissingHost(missing),
    )


class Speko:
    """Speko client: build AI phone agents, manage phone numbers, place calls, send SMS,
    and run speech-to-text, LLM and text-to-speech.

    Example::

        from spekoai import Speko

        speko = Speko(
            api_key=os.environ["SPEKO_API_KEY"],  # starts with sk_speko_
            base_url=os.environ["SPEKO_API_URL"],
            router_url=os.environ["SPEKO_ROUTER_URL"],
        )
        result = speko.transcribe(wav_bytes, language="es-MX")
    """

    usage: UsageResource
    credits: CreditsResource
    voice: VoiceResource
    voices: VoicesResource
    sessions: SessionsResource
    phone_numbers: PhoneNumbersResource
    agents: AgentsResource
    knowledge_bases: KnowledgeBasesResource
    calls: CallsResource
    callbacks: CallbacksResource
    webhooks: WebhooksResource
    sms: SmsResource

    def __init__(
        self,
        *,
        api_key: str,
        base_url: Optional[str] = None,
        router_url: Optional[str] = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        _check_key(api_key)
        self._client = _http_client(
            base_url or _env("SPEKO_API_URL"), api_key, timeout, MISSING_API_HOST
        )
        self._router_client = _http_client(
            router_url or _env("SPEKO_ROUTER_URL"), api_key, timeout, MISSING_ROUTER_HOST
        )
        self._router = RouterCalls(self._router_client)
        self.usage = UsageResource(self._client)
        self.credits = CreditsResource(self._client)
        self.voice = VoiceResource(self._client)
        self.voices = VoicesResource(self._client)
        self.sessions = SessionsResource(self._client)
        self.phone_numbers = PhoneNumbersResource(self._client)
        self.agents = AgentsResource(self._client)
        self.knowledge_bases = KnowledgeBasesResource(self._client)
        self.calls = CallsResource(self._client)
        self.callbacks = CallbacksResource(self._client)
        self.webhooks = WebhooksResource(self._client)
        self.sms = SmsResource(self._client)

    def close(self) -> None:
        self._client.close()
        self._router_client.close()

    def __enter__(self) -> Speko:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def transcribe(
        self,
        audio: bytes,
        *,
        language: Optional[str] = None,
        routing: RoutingInput = None,
        keywords: Optional[list[str]] = None,
        word_timestamps: Optional[bool] = None,
        diarization: Optional[bool] = None,
        idempotency_key: Optional[str] = None,
    ) -> TranscribeResult:
        """Transcribe one PCM16 WAV clip (at most 7,200 s and 64 MiB) on the
        router: POST /v1/stt/transcriptions. Other containers raise
        SpekoConfigError before any upload. File options require a supporting
        router release and eligible model."""
        return self._router.transcribe(
            audio,
            idempotency_key=idempotency_key,
            routing=routing,
            language=language,
            keywords=keywords,
            word_timestamps=word_timestamps,
            diarization=diarization,
        )

    def transcribe_stream(
        self,
        audio: bytes,
        *,
        language: str,
        optimize_for: Optional[OptimizeFor] = None,
        content_type: str = "audio/wav",
        constraints: ConstraintsInput = None,
        keywords: Optional[list[str]] = None,
        word_timestamps: bool = False,
    ) -> Generator[TranscribeStreamEvent, None, None]:
        """Read the router's file transcription events after one upload."""
        return self._router.transcribe_stream(
            audio, language=language, optimize_for=optimize_for, content_type=content_type,
            constraints=constraints, keywords=keywords, word_timestamps=word_timestamps,
        )

    def synthesize(
        self,
        text: str,
        *,
        audio: AudioInput,
        voice: Optional[str] = None,
        language: Optional[str] = None,
        routing: RoutingInput = None,
        provider_options: Optional[ProviderOptions] = None,
        idempotency_key: Optional[str] = None,
    ) -> SynthesizeResult:
        """Synthesize text into raw audio in exactly the audio format given
        ({"encoding": "pcm_s16le", "sample_rate_hz": 24000, "channels": 1}):
        POST /v1/tts/speech on the router."""
        return self._router.synthesize(
            text,
            idempotency_key=idempotency_key,
            audio=audio,
            routing=routing,
            voice=voice,
            language=language,
            provider_options=provider_options,
        )

    def synthesize_stream(
        self,
        text: str,
        *,
        audio: AudioInput,
        voice: Optional[str] = None,
        language: Optional[str] = None,
        routing: RoutingInput = None,
        provider_options: Optional[ProviderOptions] = None,
        idempotency_key: Optional[str] = None,
    ) -> SynthesizeStream:
        """Read the router audio as it arrives with the same options as synthesize."""
        return self._router.synthesize_stream(
            text,
            idempotency_key=idempotency_key,
            audio=audio,
            routing=routing,
            voice=voice,
            language=language,
            provider_options=provider_options,
        )

    def complete(
        self,
        *,
        input: list[ItemInput],
        max_output_tokens: int,
        routing: RoutingInput = None,
        tools: Optional[list[ToolInput]] = None,
        response_format: ResponseFormatInput = None,
        temperature: Optional[float] = None,
        top_p: Optional[float] = None,
        idempotency_key: Optional[str] = None,
    ) -> CompleteResult:
        """Run an LLM response on the router: POST /v1/llm/responses.
        max_output_tokens is required: the router reserves credit for it."""
        return self._router.complete(
            idempotency_key=idempotency_key,
            input=input,
            max_output_tokens=max_output_tokens,
            routing=routing,
            tools=tools,
            response_format=response_format,
            temperature=temperature,
            top_p=top_p,
        )

    def complete_stream(
        self,
        *,
        input: list[ItemInput],
        max_output_tokens: int,
        routing: RoutingInput = None,
        tools: Optional[list[ToolInput]] = None,
        response_format: ResponseFormatInput = None,
        temperature: Optional[float] = None,
        top_p: Optional[float] = None,
        idempotency_key: Optional[str] = None,
    ) -> Iterator[CompleteStreamEvent]:
        """Stream an LLM response from the router as server-sent events. Raises
        SpekoApiError on an error event, and STREAM_TRUNCATED when the stream
        closes without response.completed."""
        return self._router.complete_stream(
            idempotency_key=idempotency_key,
            input=input,
            max_output_tokens=max_output_tokens,
            routing=routing,
            tools=tools,
            response_format=response_format,
            temperature=temperature,
            top_p=top_p,
        )


class AsyncSpeko:
    """Async Speko client.

    Example::

        from spekoai import AsyncSpeko

        async with AsyncSpeko(
            api_key=os.environ["SPEKO_API_KEY"],
            base_url=os.environ["SPEKO_API_URL"],
            router_url=os.environ["SPEKO_ROUTER_URL"],
        ) as speko:
            result = await speko.transcribe(wav_bytes, language="es-MX")
    """

    usage: AsyncUsageResource
    credits: AsyncCreditsResource
    voice: AsyncVoiceResource
    voices: AsyncVoicesResource
    sessions: AsyncSessionsResource
    phone_numbers: AsyncPhoneNumbersResource
    agents: AsyncAgentsResource
    knowledge_bases: AsyncKnowledgeBasesResource
    calls: AsyncCallsResource
    callbacks: AsyncCallbacksResource
    webhooks: AsyncWebhooksResource
    sms: AsyncSmsResource

    def __init__(
        self,
        *,
        api_key: str,
        base_url: Optional[str] = None,
        router_url: Optional[str] = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        _check_key(api_key)
        self._client = _async_http_client(
            base_url or _env("SPEKO_API_URL"), api_key, timeout, MISSING_API_HOST
        )
        self._router_client = _async_http_client(
            router_url or _env("SPEKO_ROUTER_URL"), api_key, timeout, MISSING_ROUTER_HOST
        )
        self._router = AsyncRouterCalls(self._router_client)
        self.usage = AsyncUsageResource(self._client)
        self.credits = AsyncCreditsResource(self._client)
        self.voice = AsyncVoiceResource(self._client)
        self.voices = AsyncVoicesResource(self._client)
        self.sessions = AsyncSessionsResource(self._client)
        self.phone_numbers = AsyncPhoneNumbersResource(self._client)
        self.agents = AsyncAgentsResource(self._client)
        self.knowledge_bases = AsyncKnowledgeBasesResource(self._client)
        self.calls = AsyncCallsResource(self._client)
        self.callbacks = AsyncCallbacksResource(self._client)
        self.webhooks = AsyncWebhooksResource(self._client)
        self.sms = AsyncSmsResource(self._client)

    async def close(self) -> None:
        await self._client.aclose()
        await self._router_client.aclose()

    async def __aenter__(self) -> AsyncSpeko:
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.close()

    async def connect_realtime(
        self,
        *,
        model: str,
        provider: RealtimeProvider = "google",
        provider_token: Optional[str] = None,
        instructions: Optional[str] = None,
        tools: Sequence[dict[str, Any]] = (),
        idempotency_key: Optional[str] = None,
        manual_turns: bool = False,
    ) -> AsyncRealtimeSession:
        """Connect directly to a provider. Set manual_turns to disable xAI server VAD."""
        return await connect_realtime(
            self._client, provider=provider, model=model, provider_token=provider_token, instructions=instructions, tools=tools,
            idempotency_key=idempotency_key, manual_turns=manual_turns,
        )

    async def transcribe(
        self,
        audio: bytes,
        *,
        language: Optional[str] = None,
        routing: RoutingInput = None,
        keywords: Optional[list[str]] = None,
        word_timestamps: Optional[bool] = None,
        diarization: Optional[bool] = None,
        idempotency_key: Optional[str] = None,
    ) -> TranscribeResult:
        """See Speko.transcribe."""
        return await self._router.transcribe(
            audio,
            idempotency_key=idempotency_key,
            routing=routing,
            language=language,
            keywords=keywords,
            word_timestamps=word_timestamps,
            diarization=diarization,
        )

    def transcribe_stream(
        self,
        audio: bytes,
        *,
        language: str,
        optimize_for: Optional[OptimizeFor] = None,
        content_type: str = "audio/wav",
        constraints: ConstraintsInput = None,
        keywords: Optional[list[str]] = None,
        word_timestamps: bool = False,
    ) -> AsyncGenerator[TranscribeStreamEvent, None]:
        """Read the router's file transcription events after one upload."""
        return self._router.transcribe_stream(
            audio, language=language, optimize_for=optimize_for, content_type=content_type,
            constraints=constraints, keywords=keywords, word_timestamps=word_timestamps,
        )

    async def synthesize(
        self,
        text: str,
        *,
        audio: AudioInput,
        voice: Optional[str] = None,
        language: Optional[str] = None,
        routing: RoutingInput = None,
        provider_options: Optional[ProviderOptions] = None,
        idempotency_key: Optional[str] = None,
    ) -> SynthesizeResult:
        """See Speko.synthesize."""
        return await self._router.synthesize(
            text,
            idempotency_key=idempotency_key,
            audio=audio,
            routing=routing,
            voice=voice,
            language=language,
            provider_options=provider_options,
        )

    async def synthesize_stream(
        self,
        text: str,
        *,
        audio: AudioInput,
        voice: Optional[str] = None,
        language: Optional[str] = None,
        routing: RoutingInput = None,
        provider_options: Optional[ProviderOptions] = None,
        idempotency_key: Optional[str] = None,
    ) -> AsyncSynthesizeStream:
        """Read the router audio as it arrives with the same options as synthesize."""
        return await self._router.synthesize_stream(
            text,
            idempotency_key=idempotency_key,
            audio=audio,
            routing=routing,
            voice=voice,
            language=language,
            provider_options=provider_options,
        )

    async def complete(
        self,
        *,
        input: list[ItemInput],
        max_output_tokens: int,
        routing: RoutingInput = None,
        tools: Optional[list[ToolInput]] = None,
        response_format: ResponseFormatInput = None,
        temperature: Optional[float] = None,
        top_p: Optional[float] = None,
        idempotency_key: Optional[str] = None,
    ) -> CompleteResult:
        """See Speko.complete."""
        return await self._router.complete(
            idempotency_key=idempotency_key,
            input=input,
            max_output_tokens=max_output_tokens,
            routing=routing,
            tools=tools,
            response_format=response_format,
            temperature=temperature,
            top_p=top_p,
        )

    def complete_stream(
        self,
        *,
        input: list[ItemInput],
        max_output_tokens: int,
        routing: RoutingInput = None,
        tools: Optional[list[ToolInput]] = None,
        response_format: ResponseFormatInput = None,
        temperature: Optional[float] = None,
        top_p: Optional[float] = None,
        idempotency_key: Optional[str] = None,
    ) -> AsyncIterator[CompleteStreamEvent]:
        """See Speko.complete_stream. Use with async for."""
        return self._router.complete_stream(
            idempotency_key=idempotency_key,
            input=input,
            max_output_tokens=max_output_tokens,
            routing=routing,
            tools=tools,
            response_format=response_format,
            temperature=temperature,
            top_p=top_p,
        )

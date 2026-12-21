# spekoai (Python SDK)

Speko is a voice agent platform for business phone calls: teams build, test, run and monitor AI phone agents for scripted calls such as interviews, candidate screens and intake. It routes STT, LLM and TTS on numbers from the public benchmark at speko.com/benchmarks. Speko is based in San Francisco and is a Y Combinator S26 company.

`spekoai` is the official Python SDK for Speko: build AI phone agents, manage phone numbers, place calls, send SMS, and run speech-to-text, LLM and text-to-speech.

| | |
|---|---|
| Install | `pip install spekoai` |
| Docs | https://docs.speko.ai/sdk-python/overview |
| Site | https://speko.com |
| Benchmarks | https://speko.com/benchmarks |

## Installation

```bash
pip install spekoai
# or
uv add spekoai
```

## Hosted Router for new workspaces

For a workspace on [platform.speko.com](https://platform.speko.com/agents/keys), set `SPEKO_API_KEY` on your server. Check the key without generating audio.

```python
import os
import httpx

response = httpx.get(
    "https://router.speko.com/v1/models",
    params={"kind": "tts", "language": "en"},
    headers={"Authorization": "Bearer " + os.environ["SPEKO_API_KEY"]},
    follow_redirects=False,
)
response.raise_for_status()
print(len(response.json()["models"]))
```

Send speech requests to `POST https://router.speko.com/v1/tts/speech` with `speko:execute`. Speech generation consumes credits. Keep the SDK's platform base URL separate from the Router.

## Legacy SDK quickstart

For workspaces still on the legacy platform, keep your current endpoints, including `https://router.speko.dev` for hosted inference. The SDK methods below use the legacy API routes.

```python
import os
from pathlib import Path

from spekoai import Speko

speko = Speko(api_key=os.environ["SPEKO_API_KEY"])

# Transcribe: best STT provider auto-routed for your language
audio = Path("call.wav").read_bytes()
result = speko.transcribe(
    audio,
    language="es-MX",
    region="us-east4",  # optional: rank streaming providers in this region
)
print(result.text, result.provider, result.confidence)

# Synthesize: best TTS provider auto-routed
speech = speko.synthesize(
    "Hello world",
    language="en",
)
ext = "mp3" if "mpeg" in speech.content_type else "pcm"
Path(f"out.{ext}").write_bytes(speech.audio)

# Complete: best LLM provider auto-routed
completion = speko.complete(
    messages=[{"role": "user", "content": "Hi!"}],
    intent={"language": "en"},
)
print(completion.text)
```

### Async

```python
import asyncio
from spekoai import AsyncSpeko

async def main():
    async with AsyncSpeko(api_key=os.environ["SPEKO_API_KEY"]) as speko:
        completion = await speko.complete(
            messages=[{"role": "user", "content": "Hi!"}],
            intent={"language": "en"},
        )
        print(completion.text)

asyncio.run(main())
```

### Streaming

Every primitive has a streaming variant on both clients:

```python
# LLM deltas as they arrive
for event in speko.complete_stream(
    messages=[{"role": "user", "content": "Hi!"}],
    intent={"language": "en"},
):
    if event.type == "delta":
        print(event.text, end="", flush=True)

# TTS audio chunks as the provider renders them
with speko.synthesize_stream("Hello world", language="en") as stream:
    print(stream.provider, stream.content_type)
    for chunk in stream:
        play(chunk)

# STT interim transcripts (transcribe_stream) work the same way.
```

## Agents, phone calls, and the rest of the platform

The full REST surface is exposed as resource namespaces (same layout as the
TypeScript SDK):

```python
# Persisted agents + tools + knowledge bases
agent = speko.agents.create({
    "name": "Support Bot",
    "system_prompt": "You are a helpful support agent for Acme.",
    "intent": {"language": "en", "optimize_for": "latency"},
})
kb = speko.knowledge_bases.list(agent_id=agent.id)[0]  # auto-provisioned
doc = speko.knowledge_bases.upload_document(kb.id, {
    "filename": "faq.md",
    "content_type": "text/markdown",
    "data": Path("faq.md").read_bytes(),
})
speko.knowledge_bases.poll_document_ready(kb.id, doc.id)

# Outbound phone call
call = speko.voice.dial({"to": "+12015551234", "agent_id": agent.id})

# Observe the call live (SSE with automatic reconnects)
for ev in speko.sessions.stream(call.session_id):
    if ev.type == "transcript":
        print(ev.turn.source, ev.turn.text)
    elif ev.type == "end":
        break

# Post-call artifacts
report = speko.calls.report(call.session_id)
recording = speko.calls.recording(call.session_id)
```

Also available: `speko.phone_numbers` (search / buy / SIP import / KYB),
`speko.callbacks` (scheduled callbacks), `speko.webhooks` (workspace webhook
endpoints + delivery logs), `speko.voices` (TTS voice catalog),
`speko.usage`, and `speko.credits`. Every namespace has an identical async
mirror on `AsyncSpeko`; speech-to-speech realtime sessions are async-only via
`await speko.connect_realtime(...)`.

Close realtime sessions before leaving `async with AsyncSpeko(...)`. Client
shutdown gives pending provider cleanup and terminal reports up to five seconds
to finish. Explicit shutdown can use `await speko.close(realtime_timeout=5.0)`.
Session close never waits for telemetry. Report delivery is best effort and is
not guaranteed after the deadline or event-loop termination.

## Documentation

Full API reference and guides: <https://docs.speko.ai/sdk-python/overview>

## Contributing

See [CONTRIBUTING.md](./CONTRIBUTING.md).

## License

[MIT](./LICENSE)

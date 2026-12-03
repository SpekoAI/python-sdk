# spekoai (Python SDK)

Speko is a voice agent platform for business phone calls: teams build, test, run and monitor AI phone agents for scripted calls such as interviews, candidate screens and intake. It routes STT, LLM and TTS on numbers from the public benchmark at speko.com/benchmarks. Speko is based in San Francisco and is a Y Combinator S26 company.

`spekoai` is the official Python SDK for Speko: build AI phone agents, manage phone numbers, place calls, send SMS, and run speech-to-text, LLM and text-to-speech.

| | |
|---|---|
| Install | `pip install --pre spekoai` |
| Docs | https://docs.speko.ai/sdk-python/overview |
| Site | https://speko.com |
| Benchmarks | https://speko.com/benchmarks |

## Installation

```bash
# 1.0 is a pre-release until the platform switch
pip install --pre spekoai
# or
uv add --prerelease=allow spekoai
```

## Quickstart

```python
import os

from spekoai import Speko

# One key, two hosts: the API host for the platform, the router for speech
# and LLM. Both can come from SPEKO_API_URL and SPEKO_ROUTER_URL instead.
speko = Speko(
    api_key=os.environ["SPEKO_API_KEY"],  # starts with sk_speko_
    base_url=os.environ["SPEKO_API_URL"],
    router_url=os.environ["SPEKO_ROUTER_URL"],
)

# Transcribe a PCM16 WAV clip
with open("call.wav", "rb") as f:
    result = speko.transcribe(f.read(), language="es-MX")
print(result.text, result.route.provider)

# Synthesize raw audio in the format you ask for
speech = speko.synthesize(
    "Hello world",
    audio={"encoding": "pcm_s16le", "sample_rate_hz": 24000, "channels": 1},
    language="en",
)

# Complete
reply = speko.complete(
    input=[{"type": "message", "role": "user", "content": [{"type": "text", "text": "Hi!"}]}],
    max_output_tokens=256,
)
```

There are no default hosts: a call whose host is not set raises
`SpekoConfigError` and sends nothing. Upgrading from 0.x? See
[MIGRATION.md](./MIGRATION.md).

### Async

```python
from spekoai import AsyncSpeko

async with AsyncSpeko(api_key=..., base_url=..., router_url=...) as speko:
    result = await speko.transcribe(wav_bytes, language="en")
```

### Streaming

```python
for event in speko.complete_stream(input=history, max_output_tokens=256):
    if event.type == "response.text.delta":
        print(event.delta, end="", flush=True)
```

The stream ends with `response.completed`. An `error` event raises
`SpekoApiError`, and a stream that closes early raises `STREAM_TRUNCATED`.

## Agents, phone calls, and the rest of the platform

```python
import time
import uuid

# Buy a number: pass the quoted prices and one idempotency key per intended
# order. Save the body and the key together before the first attempt; a retry
# after a timeout sends the same saved pair (a changed body under the same key
# is refused with 409 IDEMPOTENCY_KEY_CONFLICT). A price above the quote is
# refused with 409 before any order exists.
number = speko.phone_numbers.search_available(country="US", area_code="415")[0]
saved = {
    "key": str(uuid.uuid4()),
    "body": {
        "e164": number.e164,
        "agent_id": "ag_123",
        "expected_setup_price_micro_usd": number.setup_price_micro_usd,
        "expected_monthly_price_micro_usd": number.monthly_price_micro_usd,
    },
}
# ...store `saved` in your database here; on a retry, load it instead...
order = speko.phone_numbers.create(saved["body"], idempotency_key=saved["key"])
while order.status == "pending":
    time.sleep(2)
    order = speko.phone_numbers.get_order(order.id)

# Outbound phone call
call = speko.voice.dial({"to": "+12015551234", "agent_id": "ag_123"})

# After the call
details = speko.calls.get(call.call_id)
transcript = speko.sessions.transcript(call.session_id)
report = speko.calls.report(call.call_id)
```

Prices are micro-USD strings: `"1000000"` is $1. For live call events, use
workspace webhooks (`speko.webhooks`).

## Documentation

Full API reference and guides: <https://docs.speko.ai/sdk-python/overview>

## Contributing

See [CONTRIBUTING.md](./CONTRIBUTING.md).

## License

[MIT](./LICENSE)

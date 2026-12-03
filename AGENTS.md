# AGENTS.md

Guidance for AI coding agents working with `spekoai` (Python SDK).

## What this is

`spekoai` is the official Python SDK for [Speko](https://speko.com), a voice agent platform for business phone calls. It builds AI phone agents, manages phone numbers, places calls, sends SMS, and runs speech-to-text, LLM and text-to-speech. Speech and LLM calls (`transcribe`, `synthesize`, `complete`, `complete_stream`) go to the router host; platform resources (`agents`, `knowledge_bases`, `phone_numbers`, `calls`, `callbacks`, `sessions`, `voice.dial`, `voices`, `webhooks`, `sms`, `usage`, `credits`) go to the API host. Sync (`Speko`) and async (`AsyncSpeko`) clients are included. The package ships `py.typed`.

## Install

```bash
pip install --pre spekoai
```

## Quickstart

```python
import os

from spekoai import Speko

speko = Speko(
    api_key=os.environ["SPEKO_API_KEY"],  # starts with sk_speko_
    base_url=os.environ["SPEKO_API_URL"],
    router_url=os.environ["SPEKO_ROUTER_URL"],
)
result = speko.transcribe(wav_bytes, language="es-MX")
speech = speko.synthesize(
    "Hello world", audio={"encoding": "pcm_s16le", "sample_rate_hz": 24000, "channels": 1}
)
reply = speko.complete(
    input=[{"type": "message", "role": "user", "content": [{"type": "text", "text": "Hi!"}]}],
    max_output_tokens=256,
)
```

There are no default hosts. 0.x code: see `MIGRATION.md`.

Async usage mirrors the sync API via `AsyncSpeko` (see README).

## Auth

Create an API key in the Speko dashboard and set `SPEKO_API_KEY`. Keys start with `sk_speko_`; the SDK refuses any other prefix. New accounts get starter credit with no card required.

## Agent resources

- Machine-readable docs index: <https://docs.speko.ai/llms.txt> (full corpus: <https://docs.speko.ai/llms-full.txt>)
- Hosted MCP server: `https://mcp.speko.ai/mcp` (Platform API key). One-command setup for Claude Code, Codex, OpenCode, and Cursor: `npx @spekoai/mcp@latest init`
- Python SDK docs: <https://docs.speko.ai/sdk-python/overview>
- Full documentation: <https://docs.speko.ai>

## Repo notes

The 1.x line lives on the `next` branch and ships to PyPI as pre-releases (`1.0.0rcN`); `main` still carries 0.x. Tests run on GitHub Actions (`.github/workflows/ci.yml`). Wire fixtures in `tests/fixtures` are copied from the platform's schemas and the router's relayapi spec at the commits they name; `tests/test_wire.py` checks the SDK against them.

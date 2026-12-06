# AGENTS.md

Guidance for AI coding agents working with `spekoai` (Python SDK).

## What this is

`spekoai` is the official Python SDK for [Speko](https://speko.com), a voice agent platform for business phone calls. It builds AI phone agents, manages phone numbers, places calls, sends SMS, and runs speech-to-text, LLM and text-to-speech, with STT, LLM and TTS routed on numbers from the public benchmark at speko.com/benchmarks. Full voice stack: speech-to-text, text-to-speech, and LLM completion (with tool calling) behind a single typed client, each with a streaming variant (`transcribe_stream`, `synthesize_stream`, `complete_stream`). Platform resources are exposed as namespaces mirroring the TypeScript SDK: `agents` (+ `agents.tools`), `knowledge_bases`, `phone_numbers`, `calls`, `callbacks`, `sessions` (transcript + live SSE `stream`), `voice.dial`, `voices`, `webhooks` (+ `webhooks.deliveries`), `usage`, and `credits`. Sync (`Speko`) and async (`AsyncSpeko`) clients are included; speech-to-speech realtime is async-only (`connect_realtime`). The package ships `py.typed`.

## Install

```bash
pip install spekoai
```

## Quickstart

```python
import os

from spekoai import Speko

speko = Speko(api_key=os.environ["SPEKO_API_KEY"])
result = speko.transcribe(audio_bytes, language="es-MX")
speech = speko.synthesize("Hello world", language="en")
completion = speko.complete(messages=[{"role": "user", "content": "Hi!"}], intent={"language": "en"})
```

Async usage mirrors the sync API via `AsyncSpeko` (see README).

## Auth

Sign up at [platform.speko.dev](https://platform.speko.dev), mint a key at [platform.speko.dev/agents/keys](https://platform.speko.dev/agents/keys), and set `SPEKO_API_KEY`. New accounts get starter credit with no card required.

## Agent resources

- Machine-readable docs index: <https://docs.speko.ai/llms.txt> (full corpus: <https://docs.speko.ai/llms-full.txt>)
- Hosted MCP server: `https://mcp.speko.ai/mcp` (Platform API key). One-command setup for Claude Code, Codex, OpenCode, and Cursor: `npx @spekoai/mcp@latest init`
- Python SDK docs: <https://docs.speko.ai/sdk-python/overview>
- Full documentation: <https://docs.speko.ai>

## Repo notes

This repository is a read-mostly mirror of `packages/sdk-python` in the Speko platform monorepo (SpekoAI/platform). Issues and PRs are welcome here; merged changes are synced back upstream automatically.

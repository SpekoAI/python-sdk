# Migrating from 0.x to 1.0

1.0 is the SDK for the new Speko platform. It talks to two hosts with one key:

- the **API host** (`base_url`, or `SPEKO_API_URL`) for agents, calls, numbers, SMS, webhooks and the rest of the platform;
- the **router** (`router_url`, or `SPEKO_ROUTER_URL`) for `transcribe`, `synthesize`, `complete` and `complete_stream`.

1.0 ships as a pre-release: `pip install --pre spekoai`, or pin `spekoai==1.0.0rc1`.

## Client

| 0.x | 1.0 |
|---|---|
| `Speko(api_key=...)` used a built-in host | Set both hosts: `Speko(api_key=..., base_url=..., router_url=...)`, or `SPEKO_API_URL` and `SPEKO_ROUTER_URL`. There are no defaults. A call that needs a missing host raises `SpekoConfigError` naming the argument and the variable, and sends nothing |
| Any API key string | The key must start with `sk_speko_`; another prefix raises `SpekoConfigError` (a `ValueError`) in the constructor |
| Errors `{error, code}` only | `SpekoApiError` also reads the router's `{"error": {"code", "message", "hint", "retryable", "request_id"}}`; router codes are lower case and `hint`, `retryable`, `request_id` are set when sent |
| `AsyncSpeko.close(realtime_timeout=...)` | `close()` |

## Speech and LLM (router)

Native calls send an `Idempotency-Key`. Reuse `idempotency_key` for a retry of the same native request. The compatibility file event endpoint has no caller-controlled key, so retrying a lost response can charge for another execution.

| 0.x | 1.0 |
|---|---|
| `transcribe(audio, language=..., optimize_for=..., ...)` took any container | `transcribe(wav, language=..., routing=...)`. Use `keywords`, `word_timestamps`, and `diarization` on eligible models with a router release that supports native file options. PCM16 WAV only, at most 7,200 s and 64 MiB; other input raises `SpekoConfigError` before upload. Returns `TranscribeResult(text, segments, words, translation, route, usage)` |
| `transcribe_stream(...)` | Uses the router file event endpoint and yields route, final transcript and completion after file processing. Compressed input requires a relay with a decoder. The route uses one language and omits the legacy session ID, regional hint, confidence and score-run metadata. Keywords and word times only produce warnings. Use native `transcribe` for these options. Close a partially consumed stream with `close()` or `await aclose()`. |
| `synthesize(text, language=...)` returned the provider's format | `synthesize(text, audio={"encoding", "sample_rate_hz", "channels"}, voice=..., language=..., routing=..., provider_options=...)`. `audio` is required; the result holds raw audio in exactly that format, plus `provider`, `model`, `region`, `request_id`, `attempt_id`, `characters` |
| `synthesize_stream`, `SynthesizeStream` | Use the same options as `synthesize`. Use the stream as a context manager to receive raw audio chunks and metadata. |
| `agents.tools.list_chat_tools(agent_id)` | Returns router function definitions. Run tool calls in your application and submit the results to `complete`. |
| `complete(messages=..., intent=..., tools=..., tool_choice=..., reasoning_effort=...)` | `complete(input=..., max_output_tokens=..., routing=..., tools=..., response_format=..., temperature=..., top_p=...)`. `input` items are `{"type": "message", "role", "content": [{"type": "text", "text"}]}`, `function_call` and `function_result`. Returns `CompleteResult(id, route, output, stop_reason, usage)` |
| `complete_stream` yielded `CompleteStreamMeta`/`Delta`/`Done` | Yields `CompleteStreamEvent` with `type` = the router's event name. An `error` event raises `SpekoApiError`; a stream that closes without `response.completed` raises `STREAM_TRUNCATED` |
| `intent`, `optimize_for`, `constraints` on these calls | `routing={"mode": "auto", "objective", "allow_providers", "deny_providers"}` or `routing={"mode": "explicit", "provider", "model"}` (or `model="provider/model"` without `provider`). `mode` is required, `"explicit"` needs a provider and a model, and only the chosen mode's fields are sent |

## Provider-direct realtime

`AsyncSpeko.connect_realtime(provider=..., model=..., provider_token=..., instructions=..., tools=...)`
requests a client-placement plan from the cell. It requires the exact provider
and model in signed BYOK Gateway routes and a Speko API key with
`speko:execute`. Mint the short-lived `provider_token` in your provider account.
The SDK sends it only to that provider. The default provider is `google`.

| Provider | Transport | PCM16 input | Turn boundary |
| --- | --- | --- | --- |
| `google` | Gemini Live WebSocket | 16 kHz mono | `commit()` ends the input stream |
| `xai` | xAI Realtime WebSocket | 24 kHz mono | Server VAD by default. Set `manual_turns=True` to control turns with `commit()` |
| `openai` | OpenAI Realtime WebRTC | 24 kHz mono | `commit()` flushes partial RTP audio, then server VAD ends the turn after silence |

Mint the OpenAI ephemeral token with the same exact model ID as the plan.
Use the versioned ID if OpenAI reports a concrete snapshot for an alias. Use
`send_audio` with PCM bytes and `receive` for provider frames and tool calls.
OpenAI WebRTC audio arrives from the remote track as base64
`response.output_audio.delta` frames. Reply with `send_tool_result` and use the
session as an async context manager or call `close`.

Managed direct admission is available only for Gemini Live. Omit
`provider_token` for the managed credential. Managed Gemini Live reports
cumulative connected time and a final report capped at the plan's authorized
duration. The provider controls the connection lifetime.

Connection attempts raise locally on failure. A failed upgrade can leave no
cell lifecycle event, and setup failure after upgrade can report only
`session.closed`.

## Removed

| 0.x | Replacement |
|---|---|
| `ChatTool` | Pass `FunctionTool` (`name`, `description`, `parameters`) to `complete`. `agents.tools.list_chat_tools` returns these definitions. |

## Platform resources (API host)

| 0.x | 1.0 |
|---|---|
| `sessions.stream(session_id)` | `sessions.stream(session_id)` delivers status, transcript turns and end. Use workspace webhooks for the former `SessionStreamCallEvent`. |
| `calls.get(id)` returned `CallDetail` with transcript and report | Returns `Call(id, session_id, direction, agent_id, status, created_at, ended_at, legs)`. Read `sessions.transcript(call.session_id)`, `calls.report(id)`, `calls.recording(id)` |
| `calls.events(id)` | Each `CallEvent` is `(leg_id, source, type, occurred_at, applied)` |
| `calls.report(id)` | `CallReport` with `call_id`, `outcome_label`, `criteria_results`; no cost, contact, voicemail or webhook fields |
| `calls.finalize_report(id, params)` | `finalize_report(id)` returns the `CallReport` if it exists, or `CallReportPending(session_id, status="pending", available_at)`; it does not start the post-call job |
| `calls.end(id)` | `end(session_id)`: pass the session id (`VoiceDialResult.session_id`, `Call.session_id`). The telephony `call_id` that `voice.dial` now also returns answers 404 here. `status` can also be `"ended"` |
| `blind_transfer` returned `CallTransfer` | Returns the `Call`; params are only `to` |
| `warm_transfer`, `complete_warm_transfer(id, transfer_id, params)`, `cancel_warm_transfer` | Return `WarmTransfer`; `complete_warm_transfer` takes no params; `participant_identity` and `outbound_trunk_id` are gone. `screening=False` (request or destination) bridges without agent screening; a call that cannot screen is refused unless it is set |
| `callbacks.list(source_session_id=...)` sent `source_session_id` | Sends `sourceSessionId`; `ScheduledCallback` has `to`/`from_` instead of `to_number`/`from_number` |
| `voice.dial` returned `call_control_id` | Returns `call_id`; `status` is the caller's leg status |
| `voice.dial({"run_mode": "s2s"})` was refused | Works. Refused with `REALTIME_UNAVAILABLE` while no worker runs realtime, `HANDOFF_UNAVAILABLE` with `handoff`, `CALL_BEHAVIOR_UNSUPPORTED` with answering-machine settings it cannot honour, and `FISH_LIVE3_PHONE_UNSUPPORTED` on a Fish Live 3 agent. At most 3,600 s |
| `stt_options.prompt` on `voice.dial` | Removed; `keywords` and `language` remain |
| `PhoneNumberRow` | No `source`, SIP, SMS or `dispatch_metadata_template` fields; adds `monthly_price_micro_usd`, `route_to_broker_id`, `release_after`; `next_charge_at` can be `None` |
| `phone_numbers.search_available` | `AvailablePhoneNumber(e164, country, locality, region, setup_price_micro_usd, monthly_price_micro_usd, above_standard_price, warm)`; prices are micro-USD **strings**. Adds `contains` |
| `phone_numbers.create(params)` returned the number | Returns `PhoneNumberOrder` (`pending`, `completed` or `failed`). Pass `expected_setup_price_micro_usd` and `expected_monthly_price_micro_usd` from the search, and `idempotency_key=` so a retry cannot buy twice. Follow it with `get_order(id)`; `list_orders()` lists them |
| `phone_numbers.import_sip_trunk` | `import_number({"e164", "agent_id"})` returns `PbxNumber` |
| `phone_numbers.get_kyb` | No `prefill`; adds `submission_mode`, `compliance_hold`; the attestation has no `terms_url` |
| `phone_numbers.submit_kyb` | Both forms require `attestation_version`: the `required_attestation.version` from `get_kyb()`, after the signer accepted its text. A submitted declaration still needs approval before a purchase |
| `usage.get` | `minutes_cost`, `add_on_cost`, `minutes_billed_seconds` and each breakdown line’s `charge_kind` are available when the cell returns them. |

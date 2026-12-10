"""Pydantic models and literal types for the Speko Python SDK.

Most models serialize/validate using camelCase aliases to match the wire
protocol, while exposing snake_case attributes on the Python side
(``_SpekoModel``). The router's models, call reports and a few others are
snake_case on the wire: those subclass ``_SpekoSnakeModel`` and their field
names match the wire directly.
"""

from __future__ import annotations

from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, model_serializer, model_validator
from pydantic.alias_generators import to_camel

OptimizeFor = Literal["balanced", "accuracy", "latency", "cost"]
KeySource = Literal["BYOK", "MANAGED"]
CreditLedgerKind = Literal["grant", "debit", "topup", "refund", "adjustment"]


class _SpekoModel(BaseModel):
    """Base model: camelCase wire aliases, snake_case Python fields."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        extra="ignore",
    )


class _SpekoSnakeModel(BaseModel):
    """Base model for endpoints whose wire format is snake_case."""

    model_config = ConfigDict(extra="ignore")


class AllowedProviders(_SpekoModel):
    stt: Optional[list[str]] = None
    llm: Optional[list[str]] = None
    tts: Optional[list[str]] = None


class PipelineConstraints(_SpekoModel):
    """Optional allowlists layered on top of RoutingIntent.

    The router still ranks candidates by benchmark score — but if an
    ``allowed_providers`` list is set for a modality, only that subset
    is considered.
    """

    allowed_providers: Optional[AllowedProviders] = None


class RoutingIntent(_SpekoModel):
    """Routing signal for the Speko router.

    - ``language``: BCP-47 tag, e.g. ``"en"`` or ``"es-MX"``.
    - ``optimize_for``: preset that biases the weighted score.
    """

    language: str
    optimize_for: Optional[OptimizeFor] = None


# --- Chat / tools -------------------------------------------------------------


# Spoken lead-in behavior before a server-executed tool runs. `auto` lets the
# gateway decide from the tool's recent execution durations; `always` forces a
# spoken lead-in; `never` runs the tool silently.
ChatToolPreToolSpeech = Literal["auto", "always", "never"]


class AgentWebhookAuthHeaderInput(_SpekoModel):
    """Outbound auth header input — ``value`` is the plaintext credential Speko
    encrypts at rest. Required on create; omit on update to keep the value
    already stored under this header's ref."""

    name: str
    value: Optional[str] = None


class AgentWebhookAuthHeader(_SpekoModel):
    """Outbound auth header as returned by the API — value stays server-side."""

    name: str
    secret_ref: str


class ChatToolSourceInline(_SpekoModel):
    kind: Literal["inline"] = "inline"


class ChatToolSourceWebhook(_SpekoModel):
    """Webhook source referenced from a ``ChatTool`` — carries the
    ``secret_ref`` pointer into Speko's secrets store, never the plaintext."""

    kind: Literal["webhook"] = "webhook"
    url: str
    secret_ref: str
    headers: Optional[dict[str, str]] = None
    auth_headers: Optional[list[AgentWebhookAuthHeader]] = None
    timeout_ms: Optional[int] = None
    # `async` returns `async_ack` immediately while Speko dispatches the
    # webhook in the background.
    response_mode: Optional[Literal["sync", "async"]] = None
    async_ack: Optional[str] = None


class ChatToolSourceBuiltin(_SpekoModel):
    kind: Literal["builtin"] = "builtin"
    name: str
    config: Optional[Any] = None


class ChatToolSourceIntegration(_SpekoModel):
    """Integration source — binds the tool to an org-installed Speko app
    action (e.g. Google Calendar ``create_event``)."""

    kind: Literal["integration"] = "integration"
    installation_id: str
    app_key: str
    action_key: str
    config: Optional[Any] = None



# --- Router: speech and LLM ----------------------------------------------------
# Wire shapes from SpekoAI/gateway relayapi/openapi.json, the contract the
# router serves. Field names are the wire's (snake_case).

RoutingMode = Literal["auto", "explicit"]
RoutingObjective = Literal["balanced", "quality", "latency", "cost"]
StopReason = Literal["stop", "max_output_tokens", "tool_call"]
# Vendor settings, namespaced by provider: {"cartesia": {"normalization": "auto"}}.
ProviderOptions = dict[str, dict[str, Union[bool, int, float, str]]]


class Routing(_SpekoSnakeModel):
    """How the router picks a provider. Omitted entirely, routing means mode
    "auto" with objective "balanced"; given, mode is required.

    mode "auto" takes objective, allow_providers and deny_providers. mode
    "explicit" takes model (required; "provider/model" or with provider) and
    provider. The router refuses a field of the other mode, so only the
    chosen mode's fields are sent."""

    mode: RoutingMode
    objective: Optional[RoutingObjective] = None
    allow_providers: Optional[list[str]] = None
    deny_providers: Optional[list[str]] = None
    provider: Optional[str] = None
    model: Optional[str] = None

    @model_validator(mode="after")
    def _explicit_needs_model(self) -> "Routing":
        if self.mode == "explicit":
            prefix, slash, rest = (self.model or "").partition("/")
            combined = bool(slash and prefix.strip() and rest.strip())
            # The router takes the provider from the model prefix only when the
            # provider field is absent or empty; any other provider must be real.
            given = self.provider not in (None, "")
            provider_ok = bool((self.provider or "").strip()) if given else combined
            if not (self.model or "").strip() or not provider_ok:
                raise ValueError(
                    'routing mode "explicit" requires provider and model, or model "provider/model"'
                )
        return self


class Route(_SpekoSnakeModel):
    provider: str
    model: str
    region: str
    attempt_id: str


class RouterUsage(_SpekoSnakeModel):
    """Units the router measured. Which fields appear depends on the route."""

    duration_ms: Optional[int] = None
    characters: Optional[int] = None
    input_tokens: Optional[int] = None
    cached_input_tokens: Optional[int] = None
    cache_write_5m_tokens: Optional[int] = None
    cache_write_1h_tokens: Optional[int] = None
    incomplete: Optional[bool] = None
    output_tokens: Optional[int] = None
    reasoning_tokens: Optional[int] = None
    tool_calls: Optional[int] = None


class TranscriptWord(_SpekoSnakeModel):
    text: str
    start_ms: int
    end_ms: int
    speaker: Optional[str] = None


class TranscriptSegment(_SpekoSnakeModel):
    text: str
    start_ms: int
    end_ms: int
    speaker: Optional[str] = None
    language: Optional[str] = None


class TranscribeResult(_SpekoSnakeModel):
    """The answer of POST /v1/stt/transcriptions."""

    text: str
    segments: Optional[list[TranscriptSegment]] = None
    words: Optional[list[TranscriptWord]] = None
    translation: Optional[str] = None
    route: Route
    usage: RouterUsage


class TranscribeStreamMeta(_SpekoModel):
    type: Literal["meta"] = "meta"
    provider: str
    model: str
    provider_path: Optional[str] = None
    failover_count: int = 0


class TranscribeStreamTranscript(_SpekoModel):
    type: Literal["transcript"] = "transcript"
    text: str
    is_final: bool


class TranscribeStreamDone(_SpekoModel):
    type: Literal["done"] = "done"
    provider: str
    model: str
    provider_path: Optional[str] = None
    failover_count: int = 0
    text: str
    warnings: list[dict[str, Any]] = Field(default_factory=list)


TranscribeStreamEvent = Union[TranscribeStreamMeta, TranscribeStreamTranscript, TranscribeStreamDone]


class AudioConfig(_SpekoSnakeModel):
    """The output format synthesize returns, exactly."""

    encoding: Literal["pcm_s16le", "opus"]
    # 8000 to 192000.
    sample_rate_hz: int
    # 1 to 8.
    channels: int


class SynthesizeResult(_SpekoSnakeModel):
    """Raw audio in the requested format, and the route from the response headers."""

    audio: bytes
    content_type: Optional[str] = None
    provider: Optional[str] = None
    model: Optional[str] = None
    region: Optional[str] = None
    request_id: Optional[str] = None
    attempt_id: Optional[str] = None
    # Characters billed (Speko-Usage-Characters).
    characters: Optional[int] = None


class ContentPart(_SpekoSnakeModel):
    type: Literal["text"] = "text"
    text: str


class MessageItem(_SpekoSnakeModel):
    type: Literal["message"] = "message"
    role: Literal["system", "user", "assistant"]
    content: list[ContentPart]


class FunctionCallItem(_SpekoSnakeModel):
    type: Literal["function_call"] = "function_call"
    call_id: str
    name: str
    # JSON-encoded arguments.
    arguments: str


class FunctionResultItem(_SpekoSnakeModel):
    type: Literal["function_result"] = "function_result"
    call_id: str
    result: Optional[str] = None


class StructuredJsonItem(_SpekoSnakeModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    type: Literal["structured_json"] = "structured_json"
    json_: Any = Field(alias="json")


# History items: resend the whole conversation on every request.
InputItem = Union[MessageItem, FunctionCallItem, FunctionResultItem]
OutputItem = Union[MessageItem, FunctionCallItem, StructuredJsonItem]


class FunctionTool(_SpekoSnakeModel):
    """A tool the model may call. Your code runs it and sends a function_result item."""

    name: str
    description: Optional[str] = None
    # JSON Schema of the arguments.
    parameters: Optional[Any] = None


class ResponseFormat(_SpekoSnakeModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    type: Literal["json_schema"] = "json_schema"
    name: str
    schema_: Any = Field(alias="schema")
    strict: Optional[bool] = None


class CompleteResult(_SpekoSnakeModel):
    """The answer of POST /v1/llm/responses."""

    id: str
    route: Route
    output: list[OutputItem]
    stop_reason: StopReason
    usage: RouterUsage


class CompleteStreamEvent(_SpekoSnakeModel):
    """One server-sent event of a streamed response.

    type is the event name: response.created, response.item.added,
    response.text.delta, response.function_call_arguments.delta,
    response.item.completed or response.completed. The other fields are the
    event's data. Every stream ends with one response.completed; an error
    event raises SpekoApiError instead.
    """

    type: str
    response_id: Optional[str] = None
    output_index: Optional[int] = None
    item: Optional[dict[str, Any]] = None
    delta: Optional[str] = None
    stop_reason: Optional[StopReason] = None
    usage: Optional[RouterUsage] = None


# --- Voices (TTS catalog) ---------------------------------------------------


class VoiceCatalogEntry(_SpekoModel):
    # Routing-key vendor (matches allowed_providers.tts entries).
    vendor: str
    # Voice id passed through to the provider's TTS API.
    id: str
    name: str
    # The vendor's models whose voice list includes this voice. Present only
    # where a vendor's models list different voices (Paxa); None means every
    # model of the vendor speaks it.
    models: Optional[list[str]] = None


class VoicesProviderEntry(_SpekoModel):
    key: str
    name: str
    models: list[str]
    # True when the provider's voice library is account-scoped and must be
    # fetched live from the provider (currently only ElevenLabs).
    voices_fetched_live: bool


class VoicesListResult(_SpekoModel):
    voices: list[VoiceCatalogEntry]
    providers: list[VoicesProviderEntry]


# --- Usage ------------------------------------------------------------------


class UsageByProvider(_SpekoModel):
    provider: str
    metric: str
    key_source: KeySource
    charge_kind: Optional[Literal["minutes", "add_on", "included", "free", "byok"]] = None
    quantity: float
    cost: float


class UsageSummary(_SpekoModel):
    total_sessions: int
    total_minutes: float
    total_cost: float
    minutes_cost: Optional[float] = None
    minutes_billed_seconds: Optional[int] = None
    add_on_cost: Optional[float] = None
    breakdown: list[UsageByProvider]
    balance_usd: float
    currency: Literal["USD"]


# --- Credits ----------------------------------------------------------------


class OrganizationBalance(_SpekoModel):
    balance_usd: float
    currency: Literal["USD"]
    updated_at: str


class CreditLedgerEntry(_SpekoModel):
    id: str
    kind: CreditLedgerKind
    # Signed — positive for grants/topups/refunds, negative for debits.
    # Kept as string so >2**53 values survive JSON.
    amount_micro_usd: str
    metric: Optional[str] = None
    provider: Optional[str] = None
    session_id: Optional[str] = None
    router_request_id: Optional[str] = None
    created_at: str


class CreditLedgerPage(_SpekoModel):
    entries: list[CreditLedgerEntry]
    next_cursor: Optional[str] = None


# --- Voice (phone dial) -------------------------------------------------------


class VoiceDialLlmOptions(_SpekoModel):
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None


class VoiceDialSttOptions(_SpekoModel):
    keywords: Optional[list[str]] = None
    language: Optional[str] = None


class VoiceDialTtsOptions(_SpekoModel):
    sample_rate: Optional[int] = None
    speed: Optional[float] = None


class TurnHandlingEndpointing(_SpekoModel):
    min_delay: Optional[float] = None
    max_delay: Optional[float] = None


class TurnHandlingInterruption(_SpekoModel):
    mode: Optional[Literal["adaptive", "vad"]] = None
    min_duration: Optional[float] = None
    min_words: Optional[int] = None


class TurnHandlingVad(_SpekoModel):
    """Local VAD for cascaded calls. Omit to use Silero."""

    provider: Literal["silero", "ai-coustics"]


class TurnHandlingNoiseCancellation(_SpekoModel):
    """Caller-leg input enhancement (ai-coustics). Omit for the platform
    default; ``enabled=False`` turns it off; ``model`` is plain Quail (default)
    or Quail Voice Focus (primary-speaker isolation, explicit opt-in)."""

    enabled: bool
    model: Optional[Literal["quail", "quail-voice-focus"]] = None


class TurnHandling(_SpekoModel):
    """Per-call turn-taking overrides. ``greet_first`` defaults ON for
    outbound: the greeting plays immediately while AMD classifies in the
    background. Pass False to hold the greeting for the AMD verdict."""

    vad: Optional[TurnHandlingVad] = None
    noise_cancellation: Optional[TurnHandlingNoiseCancellation] = None
    profile: Optional[Literal["conversational", "ivr", "ivr_patient"]] = None
    endpointing: Optional[TurnHandlingEndpointing] = None
    interruption: Optional[TurnHandlingInterruption] = None
    turn_detection: Optional[Union[bool, Literal["stt"]]] = None
    context_threshold: Optional[bool] = None
    greet_first: Optional[bool] = None
    # The only keys the keypad tool may press (subset of 0-9 * #).
    keypad_allowed_keys: Optional[list[str]] = None
    # Seconds on a voicemail greeting or an unanswered call screener before
    # the call ends (30-600, default 120).
    machine_budget_seconds: Optional[int] = None


class TelephonyAmd(_SpekoModel):
    mode: Optional[Literal["agent", "carrier", "disabled"]] = None
    timeout_seconds: Optional[float] = None


class TelephonyOptions(_SpekoModel):
    """Per-call SIP routing hints. Carrier AMD requires trunk/provider
    support."""

    region: Optional[str] = None
    amd: Optional[TelephonyAmd] = None
    # Keys pressed after the far end answers, before the agent's first turn:
    # a phone-menu path you already know, such as "ww1w8". Digits 0-9, * and
    # #, with w or , for a half-second pause. Overrides the agent's saved
    # outboundDtmf; "" presses nothing on this call.
    dtmf: Optional[str] = None


class VoiceDialHandoff(_SpekoModel):
    """The user's own phone, for a call placed on their behalf."""

    # E.164. The agent rings it and connects the user when the other side
    # asks for the account holder (a warm transfer).
    to: str
    # How the agent refers to the user, e.g. their first name.
    name: Optional[str] = None


class VoiceDialParams(_SpekoModel):
    """Parameters for ``speko.voice.dial`` — POST /v1/sessions/phone."""

    # Destination number in E.164 format (e.g. "+12015551234").
    to: str
    # Caller ID. Falls back to the org default if omitted server-side.
    from_: Optional[str] = Field(default=None, alias="from")
    # Persisted assistant to run for this call. When supplied, `intent` can
    # be omitted.
    agent_id: Optional[str] = None
    intent: Optional[RoutingIntent] = None
    constraints: Optional[PipelineConstraints] = None
    # TTS voice id passed through to the picked TTS provider.
    voice: Optional[str] = None
    system_prompt: Optional[str] = None
    # Optional first utterance. Omit to use the agent default.
    first_message: Optional[str] = None
    # Call-time values for template variables in system_prompt /
    # first_message. Sending this key (even {}) compiles both strings as
    # Liquid templates at call-create time. Unresolved names fail the request
    # with 400 MISSING_TEMPLATE_VARIABLES. Keys under `system.` are rejected.
    variables: Optional[dict[str, str]] = None
    # Per-call values for TOOLS ONLY (e.g. an access token scoped to the
    # callee, a per-tenant base URL). Never rendered into the prompt or the
    # model's context; stored encrypted and released only to tool execution
    # (`session.secrets.<name>` in custom-code tools, `{{name}}` in webhook
    # url/headers). Identifier-shaped names; up to 32 entries, 6 chars-4 KB each.
    tool_secrets: Optional[dict[str, str]] = None
    llm: Optional[VoiceDialLlmOptions] = None
    tts_options: Optional[VoiceDialTtsOptions] = None
    stt_options: Optional[VoiceDialSttOptions] = None
    # Server-side wall-clock cap in seconds. Clamped server-side to 30s-4h.
    max_duration_seconds: Optional[int] = None
    # How long the call rings before it ends as a no-answer, in whole seconds
    # (20-45, default 45). Counted from when the phone starts ringing. Overrides
    # the agent's ring_timeout_seconds. Outside 20-45 -> 400
    # RING_TIMEOUT_OUT_OF_RANGE.
    ring_timeout_seconds: Optional[int] = None
    # Brings the user into the call when asked for. Calls without agent_id
    # only (400 HANDOFF_REQUIRES_AGENTLESS_CALL).
    handoff: Optional[VoiceDialHandoff] = None
    turn_handling: Optional[TurnHandling] = None
    # "s2s" runs the call on a realtime (speech-to-speech) model; default is the
    # agent's own run mode. A realtime call lasts at most 3,600 seconds and is
    # refused with 400 REALTIME_UNAVAILABLE while no worker runs realtime,
    # HANDOFF_UNAVAILABLE with handoff, CALL_BEHAVIOR_UNSUPPORTED with
    # answering-machine settings it cannot honour, and
    # FISH_LIVE3_PHONE_UNSUPPORTED on a Fish Live 3 agent.
    run_mode: Optional[Literal["cascade", "s2s"]] = None
    telephony: Optional[TelephonyOptions] = None
    # Exact-match attributes used only for workspace webhook routing.
    # Requires agent_id.
    webhook_tags: Optional[dict[str, str]] = None
    # Free-form metadata round-tripped to your webhooks.
    metadata: Optional[dict[str, object]] = None


class VoiceDialResult(_SpekoModel):
    session_id: str
    # The telephony call; calls.get(call_id) reads it.
    call_id: str
    room_name: str
    # The caller's leg status.
    status: str
    to: str
    from_: str = Field(alias="from")


# --- Sessions -----------------------------------------------------------------


class SessionToolCall(_SpekoModel):
    name: str
    args: str


class SessionSpeakerSegment(_SpekoModel):
    speaker: str
    text: str


class SessionTranscriptEntry(_SpekoModel):
    """One turn from GET /v1/sessions/:id/transcript — the lightweight live
    transcript poll. Wire keys are camelCase."""

    id: str
    index: int
    source: Literal["user", "agent", "system"]
    text: str
    started_at: str
    ended_at: Optional[str] = None
    provider: Optional[str] = None
    model: Optional[str] = None
    # Per-stage latency legs (ms) — None on user/system turns.
    eou_ms: Optional[float] = None
    llm_ttft_ms: Optional[float] = None
    tts_ttfb_ms: Optional[float] = None
    latency_status: Optional[Literal["partial", "complete", "interrupted", "error"]] = None
    conversational_latency_ms: Optional[float] = None
    # Tool calls the agent made on this turn (empty when none).
    tool_calls: list[SessionToolCall] = Field(default_factory=list)
    # Who spoke a caller turn when the session ran with
    # ``sttOptions.diarization``: "S1", "S2", … in the order the voices were
    # first heard. None on agent/system turns and without the option.
    speaker: Optional[str] = None
    # The turn split by voice, when it holds more than one (empty otherwise).
    speaker_segments: list[SessionSpeakerSegment] = Field(default_factory=list)


class SessionTranscript(_SpekoModel):
    entries: list[SessionTranscriptEntry]
    # False when the workspace keeps no transcripts: entries are returned only
    # while the call is live and are empty once it ends.
    transcript_stored: bool = True
    # True when the workspace's transcript retention period removed the words.
    transcript_expired: bool = False
    # Each turn's timing and latency with no text, when no transcript is kept.
    timings: list[SessionTranscriptEntry] = Field(default_factory=list)


class SessionStreamStatus(_SpekoModel):
    type: Literal["status"] = "status"
    status: str
    ended_at: Optional[str] = None


class SessionStreamTranscript(_SpekoModel):
    type: Literal["transcript"] = "transcript"
    turn: SessionTranscriptEntry


class SessionStreamEnd(_SpekoModel):
    type: Literal["end"] = "end"
    reason: Literal["session_ended"] = "session_ended"


SessionStreamEvent = Union[SessionStreamStatus, SessionStreamTranscript, SessionStreamEnd]


# --- Phone numbers ------------------------------------------------------------
# Wire shapes from platform-next apps/server/src/telephony/numbers.ts and
# pbx-trunk.ts. Prices are micro-USD strings: "1000000" is 1 USD.

PhoneNumberDirection = Literal["inbound", "outbound", "both"]


class PhoneNumberSetupStatus(_SpekoModel):
    status: Literal["ready", "action_required", "suspended"]
    inbound_ready: bool
    outbound_ready: bool
    agent_ready: bool
    issues: list[str]


class PhoneNumberRow(_SpekoModel):
    id: str
    organization_id: str
    e164: str
    direction: PhoneNumberDirection
    agent_id: Optional[str] = None
    # The broker inbound calls ring instead of an agent.
    route_to_broker_id: Optional[str] = None
    label: Optional[str] = None
    # The number's own voicemail greeting; None uses the workspace's.
    voicemail_greeting: Optional[str] = None
    # The caller name the carrier confirmed.
    caller_name: Optional[str] = None
    # A caller name change is being sent.
    caller_name_pending: bool = False
    # Why the carrier refused the last caller name change.
    caller_name_error: Optional[str] = None
    setup_status: PhoneNumberSetupStatus
    suspended_at: Optional[str] = None
    compliance_suspended_at: Optional[str] = None
    suspension_reason: Optional[Literal["billing", "compliance"]] = None
    # Monthly rent in micro-USD; None while the number is not rented.
    monthly_price_micro_usd: Optional[str] = None
    next_charge_at: Optional[str] = None
    # A number suspended for unpaid rent is released at this time unless paid.
    release_after: Optional[str] = None
    created_at: str
    updated_at: str


class PhoneNumberCreateParams(_SpekoModel):
    e164: str
    # ISO 3166-1 alpha-2 country the number was searched in; default US.
    country: Optional[str] = None
    direction: Optional[PhoneNumberDirection] = None
    agent_id: Optional[str] = None
    label: Optional[str] = None
    # Micro-USD strings from AvailablePhoneNumber. The order fails instead of
    # charging a different price. Required when above_standard_price is true.
    expected_setup_price_micro_usd: Optional[str] = None
    expected_monthly_price_micro_usd: Optional[str] = None


class PhoneNumberOrder(_SpekoModel):
    """What phone_numbers.create returns: follow a pending order with get_order."""

    id: str
    status: Literal["pending", "completed", "failed"]
    e164: str
    setup_price_micro_usd: str
    monthly_price_micro_usd: str
    phone_number_id: Optional[str] = None
    failure_reason: Optional[str] = None
    created_at: str
    completed_at: Optional[str] = None


class PhoneNumberImportParams(_SpekoModel):
    """Import a number your own PBX or SIP trunk carries."""

    e164: str
    agent_id: str


class PbxNumberVerification(_SpekoModel):
    expires_at: str
    attempts_left: int


class PbxNumber(_SpekoModel):
    id: str
    e164: str
    agent_id: str
    route_to_broker_id: Optional[str] = None
    verified: bool
    verification: Optional[PbxNumberVerification] = None


class PhoneNumberUpdateParams(_SpekoModel):
    direction: Optional[PhoneNumberDirection] = None
    label: Optional[str] = None
    # Pass None explicitly to unlink, a string to relink.
    agent_id: Optional[str] = None
    # Route inbound calls to a human broker's softphone instead of an agent;
    # None stops. Setting it unlinks the agent.
    route_to_broker_id: Optional[str] = None
    # Whether a new SMS thread on the number starts with agent replies on.
    sms_automation_enabled: Optional[bool] = None
    # Owner/admin-only outbound caller name (CNAM): 1 to 15 letters, digits
    # and spaces. Pass None explicitly to remove it.
    caller_name: Optional[str] = None
    # What a caller hears when this number takes a voicemail; pass None
    # explicitly to use the workspace's greeting.
    voicemail_greeting: Optional[str] = None


class AvailablePhoneNumber(_SpekoModel):
    e164: str
    country: str
    locality: Optional[str] = None
    region: Optional[str] = None
    setup_price_micro_usd: str
    monthly_price_micro_usd: str
    # The carrier's price is above the plan's: a purchase must pass both
    # expected prices.
    above_standard_price: bool
    # Already activated, so its first call works at once.
    warm: bool


PhoneNumberKybStatus = Literal["missing", "draft", "submitted", "approved", "rejected", "revoked"]
PhoneNumberKybSubmissionStatus = Literal["draft", "submitted", "approved", "rejected", "revoked"]


class PhoneNumberKybAddress(_SpekoModel):
    street: str
    city: str
    state: str
    postal_code: str
    country: str


class PhoneNumberKybBusinessProfile(_SpekoModel):
    legal_name: str
    display_name: str
    entity_type: str
    country: str
    registration_id: Optional[str] = None
    website: str
    address: PhoneNumberKybAddress
    use_case: str
    expected_usage: str


class PhoneNumberKybAuthorizedRepresentative(_SpekoModel):
    name: str
    title: str
    email: str
    phone: Optional[str] = None


class PhoneNumberKybDeclaration(_SpekoModel):
    business_name: str
    use_case: str


class PhoneNumberKybUserAttestor(_SpekoModel):
    kind: Literal["user"]
    user_id: str
    name: str
    email: str
    organization_role: Optional[str] = None


class PhoneNumberKybApiKeyAttestor(_SpekoModel):
    kind: Literal["api_key"]
    api_key_id: str


PhoneNumberKybAttestor = Union[PhoneNumberKybUserAttestor, PhoneNumberKybApiKeyAttestor]


class PhoneNumberKybAttestationContract(_SpekoModel):
    version: str
    text: str
    terms_version: str


class PhoneNumberKybDraftParams(_SpekoModel):
    business_profile: PhoneNumberKybBusinessProfile
    authorized_representative: PhoneNumberKybAuthorizedRepresentative
    attestation_accepted: Optional[bool] = None


class PhoneNumberKybSubmitParams(_SpekoModel):
    business_profile: PhoneNumberKybBusinessProfile
    authorized_representative: PhoneNumberKybAuthorizedRepresentative
    attestation_accepted: Literal[True]
    # The version get_kyb() returns in required_attestation, after the
    # signer accepted that text.
    attestation_version: str


class PhoneNumberKybMinimalSubmitParams(_SpekoModel):
    declaration: PhoneNumberKybDeclaration
    attestation_accepted: Literal[True]
    attestation_version: str


class PhoneNumberKybSubmission(_SpekoModel):
    id: str
    organization_id: str
    status: PhoneNumberKybSubmissionStatus
    business_profile: Optional[PhoneNumberKybBusinessProfile] = None
    authorized_representative: Optional[PhoneNumberKybAuthorizedRepresentative] = None
    declaration: Optional[PhoneNumberKybDeclaration] = None
    attestor: Optional[PhoneNumberKybAttestor] = None
    attestation_accepted: bool
    attestation_version: Optional[str] = None
    attestation_text: Optional[str] = None
    terms_version: Optional[str] = None
    attested_at: Optional[str] = None
    access_hold_at: Optional[str] = None
    access_hold_reason: Optional[str] = None
    submitted_by_user_id: Optional[str] = None
    submitted_by_email: Optional[str] = None
    submitted_by_api_key_id: Optional[str] = None
    submitted_at: Optional[str] = None
    reviewed_at: Optional[str] = None
    rejection_reason: Optional[str] = None
    created_at: str
    updated_at: str


class PhoneNumberKybComplianceHold(_SpekoModel):
    reason: Literal["rejected", "revoked"]
    since: str
    rejection_reason: Optional[str] = None


class PhoneNumberKybOverview(_SpekoModel):
    status: PhoneNumberKybStatus
    submission_mode: Literal["manual", "automatic_oauth", "migration_exception"]
    submission: Optional[PhoneNumberKybSubmission] = None
    declaration_prefill: PhoneNumberKybDeclaration
    required_attestation: PhoneNumberKybAttestationContract
    attestation_required: bool
    compliance_access: Literal["enabled", "awaiting_attestation", "suspended"]
    # The hold suspending the workspace's numbers, when compliance_access is
    # "suspended".
    compliance_hold: Optional[PhoneNumberKybComplianceHold] = None


# --- Agents ---------------------------------------------------------------------


class AgentIntent(_SpekoModel):
    """Routing intent for an agent's voice pipeline. Narrower than the
    top-level ``RoutingIntent`` — the agents API specifically accepts
    ``latency``, ``quality``, or ``cost`` (no ``balanced`` / ``accuracy``)."""

    language: str
    optimize_for: Optional[Literal["latency", "quality", "cost"]] = None


class AgentLlmOptions(_SpekoModel):
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None
    model: Optional[str] = None


class AgentAllowedProviders(_SpekoModel):
    stt: Optional[list[str]] = None
    llm: Optional[list[str]] = None
    tts: Optional[list[str]] = None
    s2s: Optional[list[str]] = None


class AgentStackPreferences(_SpekoModel):
    allowed_providers: Optional[AgentAllowedProviders] = None


class AgentSttOptions(_SpekoModel):
    # Vocabulary keywords forwarded to whichever STT provider the router picks.
    keywords: Optional[list[str]] = None
    # Free-text transcription context (domain, names, expected phrases), max
    # 2000 chars. Honored only by prompt-capable STT models (OpenAI
    # gpt-4o-transcribe family, AssemblyAI Universal-3 Pro tiers).
    prompt: Optional[str] = None
    # STT stream-language override ('en', 'es-MX', Deepgram's 'multi', or
    # 'auto'). Never affects stack routing — that keeps the agent language.
    language: Optional[str] = None


AgentAmbientClip = Literal[
    "office-ambience",
    "city-ambience",
    "forest-ambience",
    "crowded-room",
    "keyboard-typing",
    "keyboard-typing2",
]


def _exactly_one_source(model: Any, *, required: bool) -> Any:
    """`clip` xor `sound_id`. The server rejects both-or-neither with a 422; the
    SDK refuses the same shapes at construction so the contract is enforced
    where the mistake is made, not two network hops later."""
    has_clip = getattr(model, "clip", None) is not None
    has_sound = getattr(model, "sound_id", None) is not None
    if has_clip and has_sound:
        raise ValueError("Provide at most one of `clip` or `sound_id`, not both.")
    if required and not (has_clip or has_sound):
        raise ValueError("Provide exactly one of `clip` or `sound_id`.")
    return model


class AgentAmbientAudio(_SpekoModel):
    # A built-in clip, or `sound_id` naming an audio file the organization
    # uploaded via `/v1/sounds`. Exactly one — validated below, matching the
    # server, which rejects a body with both or neither.
    clip: Optional[AgentAmbientClip] = None
    sound_id: Optional[str] = None
    # Linear gain in [0, 16], defaulting to 1.0 — the clip's own recorded level,
    # which is not the same as "full volume". The built-ins are mastered roughly
    # 30 dB apart: office-ambience (~-52 LUFS) needs ~5-10 to be audible under
    # speech, city-ambience is about right at 1, crowded-room distorts past ~1.6.
    # An uploaded sound has no measured level — start at 1 and adjust by ear.
    volume: Optional[float] = None

    @model_validator(mode="after")
    def _check_source(self) -> AgentAmbientAudio:
        return _exactly_one_source(self, required=True)


class AgentToolCallSound(_SpekoModel):
    """Plays while a tool call is in flight and stops when it returns — the
    audible sibling of a tool's ``pre_tool_speech``. A webhook that takes
    seconds otherwise leaves dead air a caller hears as a dropped line.
    Individual tools override or silence it via their own ``tool_sound``."""

    clip: Optional[AgentAmbientClip] = None
    sound_id: Optional[str] = None
    volume: Optional[float] = None
    # Floor on audible time (default 600). Tool latency is bimodal: a cached
    # lookup returns in tens of milliseconds, and a burst of sound that short
    # reads as a glitch rather than a cue.
    min_duration_ms: Optional[int] = None
    # Silence held first (default 0), so a spoken lead-in lands before the
    # sound. A tool that finishes inside this window plays nothing at all.
    start_delay_ms: Optional[int] = None

    @model_validator(mode="after")
    def _check_source(self) -> AgentToolCallSound:
        return _exactly_one_source(self, required=True)


class AgentToolSoundOverride(_SpekoModel):
    """One tool's departure from the agent-wide tool-call sound. Omit the field
    to inherit it; ``enabled=False`` runs that tool silently; supplying a source
    swaps the sound for this tool only. At most one source: ``enabled=True``
    with neither means "on, with the agent's own sound"."""

    enabled: bool
    clip: Optional[AgentAmbientClip] = None
    sound_id: Optional[str] = None
    volume: Optional[float] = None

    @model_validator(mode="after")
    def _check_source(self) -> AgentToolSoundOverride:
        return _exactly_one_source(self, required=False)


class AgentBackgroundAudio(_SpekoModel):
    """Per-agent background audio: a continuous ambient bed, a sound played
    during tool calls, or both. Either plays on a separate media track mixed
    server-side, so it reaches both browser (WebRTC) and phone (SIP) callers."""

    ambient: Optional[AgentAmbientAudio] = None
    tool_sound: Optional[AgentToolCallSound] = None


class AgentAudioOutput(_SpekoModel):
    """Shaping of the agent's own speech, applied before the audio reaches the
    call (and so before a phone leg), whichever TTS provider spoke.

    ``gain_db`` is a static gain in dB, -24 to 12. Negative values make the
    agent quieter (-6 roughly halves the amplitude); boost saturates at full
    scale, so it clips a voice that already peaks near 0 dBFS. 0 is a
    passthrough. Background audio is not affected."""

    gain_db: float


class AgentSpeechNormalization(_SpekoModel):
    pronunciation_dictionary: Optional[dict[str, str]] = None
    text_replacements: Optional[dict[str, str]] = None


class AgentExtractionField(_SpekoModel):
    """A caller-defined post-call extraction field. The call-analysis pass
    fills each from the transcript per ``description``, typed by ``type``;
    values are delivered under the webhook payload's top-level ``custom_data``
    object keyed by ``name``. ``options`` is required for ``enum`` fields."""

    name: str
    type: Literal["string", "number", "boolean", "enum"]
    description: str
    options: Optional[list[str]] = None


class AgentLifecycleWebhookCreate(_SpekoModel):
    url: str
    # Optional per-webhook signing secret. When supplied, this endpoint signs
    # with its own secret instead of the shared org-level secret.
    secret: Optional[str] = None
    headers: Optional[dict[str, str]] = None
    auth_headers: Optional[list[AgentWebhookAuthHeaderInput]] = None
    timeout_ms: Optional[int] = None
    response_mode: Optional[Literal["sync", "async"]] = None
    async_ack: Optional[str] = None
    # Post-call data-extraction fields. Applies to the postCall webhook only.
    extraction_fields: Optional[list[AgentExtractionField]] = None


AgentLifecycleWebhookUpdate = AgentLifecycleWebhookCreate


class AgentLifecycleWebhookSerialized(_SpekoModel):
    url: str
    secret_ref: str
    headers: Optional[dict[str, str]] = None
    auth_headers: Optional[list[AgentWebhookAuthHeader]] = None
    timeout_ms: Optional[int] = None
    response_mode: Optional[Literal["sync", "async"]] = None
    async_ack: Optional[str] = None
    extraction_fields: Optional[list[AgentExtractionField]] = None


class AgentWebhooksCreate(_SpekoModel):
    pre_call: Optional[AgentLifecycleWebhookCreate] = None
    post_call: Optional[AgentLifecycleWebhookCreate] = None
    status: Optional[AgentLifecycleWebhookCreate] = None
    # Dedicated call.analysis webhook — LLM analysis results only.
    analysis: Optional[AgentLifecycleWebhookCreate] = None
    # Dedicated call.recording webhook — fires when the recording turns
    # terminal.
    recording: Optional[AgentLifecycleWebhookCreate] = None


AgentWebhooksUpdate = AgentWebhooksCreate


class AgentWebhooksSerialized(_SpekoModel):
    pre_call: Optional[AgentLifecycleWebhookSerialized] = None
    post_call: Optional[AgentLifecycleWebhookSerialized] = None
    status: Optional[AgentLifecycleWebhookSerialized] = None
    analysis: Optional[AgentLifecycleWebhookSerialized] = None
    recording: Optional[AgentLifecycleWebhookSerialized] = None


class AgentPromptVariable(_SpekoModel):
    """One prompt-variable registry entry. ``default_value`` fills the
    variable when a session/dial call omits it (empty string = declared
    optional). Without a default the variable is required per call. Names may
    not use the reserved ``system.`` namespace."""

    name: str
    default_value: Optional[str] = None
    description: Optional[str] = None


class _AgentFields(_SpekoModel):
    """Fields shared by a full agent read and an agent list entry."""

    id: str
    organization_id: str
    name: str
    voice: Optional[str] = None
    intent: AgentIntent
    llm_options: Optional[AgentLlmOptions] = None
    stack_preferences: Optional[AgentStackPreferences] = None
    stt_options: Optional[AgentSttOptions] = None
    background_audio: Optional[AgentBackgroundAudio] = None
    audio_output: Optional[AgentAudioOutput] = None
    speech_normalization: Optional[AgentSpeechNormalization] = None
    # Deprecated: use organization-owned speko.webhooks endpoints.
    webhooks: Optional[AgentWebhooksSerialized] = None
    # Keys outbound calls press after answer, before the agent's first turn.
    outbound_dtmf: Optional[str] = None
    # Hard cap on each phone call in seconds when the call names none.
    # None = the 3600 s default.
    max_duration_seconds: Optional[int] = None
    created_at: str
    updated_at: str


class AgentRow(_AgentFields):
    """A full agent, as returned by ``agents.get``, ``create`` and ``update``."""

    system_prompt: str
    # Post-call extraction schema on the agent itself - no webhook required.
    # Merged with webhooks.postCall.extraction_fields; the agent-level
    # definition wins on a name collision.
    extraction_fields: list[AgentExtractionField] = Field(default_factory=list)
    # Prompt-variable registry. Returned on single-agent reads; None = empty.
    prompt_variables: Optional[list[AgentPromptVariable]] = None


class AgentCreator(_SpekoModel):
    id: str
    name: Optional[str] = None
    email: str


class AgentListItem(_AgentFields):
    """One entry of ``agents.list``. The list omits the system prompt, prompt
    variables and extraction fields; read them with ``agents.get``."""

    created_by: Optional[AgentCreator] = None


class AgentCreateParams(_SpekoModel):
    name: str
    system_prompt: str
    voice: Optional[str] = None
    intent: AgentIntent
    llm_options: Optional[AgentLlmOptions] = None
    stack_preferences: Optional[AgentStackPreferences] = None
    stt_options: Optional[AgentSttOptions] = None
    background_audio: Optional[AgentBackgroundAudio] = None
    audio_output: Optional[AgentAudioOutput] = None
    speech_normalization: Optional[AgentSpeechNormalization] = None
    # Deprecated: use speko.webhooks.create() after creating the agent.
    webhooks: Optional[AgentWebhooksCreate] = None
    # Post-call extraction schema on the agent itself - no webhook required.
    # Merged with webhooks.postCall.extraction_fields; the agent-level
    # definition wins on a name collision.
    extraction_fields: Optional[list[AgentExtractionField]] = None
    # Declare the prompt's {{variables}} with per-agent defaults/descriptions.
    prompt_variables: Optional[list[AgentPromptVariable]] = None
    # Keys every outbound call this agent places presses after the far end
    # answers, before its first turn: a phone-menu path you already know, such
    # as "8w2". Digits 0-9, * and #, with w or , for a half-second pause. A
    # per-call telephony.dtmf on voice.dial() wins.
    outbound_dtmf: Optional[str] = None
    # Hard cap on each of this agent's phone calls in whole seconds
    # (30-14400). A per-call max_duration_seconds on voice.dial() wins.
    max_duration_seconds: Optional[int] = None


class AgentUpdateParams(_SpekoModel):
    name: Optional[str] = None
    system_prompt: Optional[str] = None
    voice: Optional[str] = None
    intent: Optional[AgentIntent] = None
    llm_options: Optional[AgentLlmOptions] = None
    stack_preferences: Optional[AgentStackPreferences] = None
    stt_options: Optional[AgentSttOptions] = None
    background_audio: Optional[AgentBackgroundAudio] = None
    audio_output: Optional[AgentAudioOutput] = None
    speech_normalization: Optional[AgentSpeechNormalization] = None
    webhooks: Optional[AgentWebhooksUpdate] = None
    # Post-call extraction schema on the agent itself - no webhook required.
    # Merged with webhooks.postCall.extraction_fields; the agent-level
    # definition wins on a name collision.
    # None leaves the schema untouched; [] clears it.
    extraction_fields: Optional[list[AgentExtractionField]] = None
    prompt_variables: Optional[list[AgentPromptVariable]] = None
    # None (passed explicitly) stops pressing keys on answer.
    outbound_dtmf: Optional[str] = None
    # None (passed explicitly) restores the 3600 s default.
    max_duration_seconds: Optional[int] = None


# --- Agent tools ---------------------------------------------------------------


class AgentToolSourceWebhookCreate(_SpekoModel):
    """Webhook source as sent to ``agents.tools.create``. The plaintext
    ``secret`` is encrypted server-side; the returned row carries
    ``secret_ref`` instead."""

    kind: Literal["webhook"] = "webhook"
    url: str
    # Plaintext shared secret. Encrypted server-side at write time.
    secret: str
    headers: Optional[dict[str, str]] = None
    auth_headers: Optional[list[AgentWebhookAuthHeaderInput]] = None
    timeout_ms: Optional[int] = None


class AgentToolSourceWebhookUpdate(_SpekoModel):
    """Webhook source as sent to ``agents.tools.update``. Unlike the create
    shape, ``secret`` is optional: omit it to keep the existing encrypted
    secret untouched, or supply a new one to rotate it."""

    kind: Literal["webhook"] = "webhook"
    url: str
    secret: Optional[str] = None
    headers: Optional[dict[str, str]] = None
    auth_headers: Optional[list[AgentWebhookAuthHeaderInput]] = None
    timeout_ms: Optional[int] = None


class AgentToolSourceWebhookSerialized(_SpekoModel):
    """Webhook source as returned by the API. The plaintext secret never
    leaves the server — only the ``secret_ref`` pointer is exposed."""

    kind: Literal["webhook"] = "webhook"
    url: str
    secret_ref: str
    headers: Optional[dict[str, str]] = None
    auth_headers: Optional[list[AgentWebhookAuthHeader]] = None
    timeout_ms: Optional[int] = None


AgentToolSourceCreate = Union[
    ChatToolSourceInline,
    AgentToolSourceWebhookCreate,
    ChatToolSourceBuiltin,
    ChatToolSourceIntegration,
]

AgentToolSourceUpdate = Union[
    ChatToolSourceInline,
    AgentToolSourceWebhookUpdate,
    ChatToolSourceBuiltin,
    ChatToolSourceIntegration,
]

AgentToolSourceSerialized = Union[
    ChatToolSourceInline,
    AgentToolSourceWebhookSerialized,
    ChatToolSourceBuiltin,
    ChatToolSourceIntegration,
]


class AgentToolSimulationLive(_SpekoModel):
    """Run the tool for real in every simulated run, including automated
    reliability checks."""

    mode: Literal["live"]


class AgentToolSimulationMock(_SpekoModel):
    """Never run the tool in a simulated run, including evals and test calls
    a user starts. ``response`` is what the model gets back instead (a string
    as-is, anything else as JSON, at most 8,192 UTF-8 bytes serialized), so a
    workflow node's output bindings still fill. Omit it for a generic
    "not executed" result."""

    mode: Literal["mock"]
    response: Any = None


# How a tool behaves in SIMULATED sessions (reliability runs, Test Set evals,
# test calls; never real calls). None/omitted = the default policy: automated
# reliability runs mock the tool, user-started evals and test calls run it.
AgentToolSimulation = Union[AgentToolSimulationLive, AgentToolSimulationMock]


class AgentToolRow(_SpekoModel):
    id: str
    agent_id: str
    name: str
    description: str
    parameters: dict[str, Any]
    source: AgentToolSourceSerialized = Field(discriminator="kind")
    # Spoken lead-in behavior before this tool executes.
    pre_tool_speech: ChatToolPreToolSpeech = "auto"
    # Per-tool override of the agent's tool-call sound; None = inherit it.
    tool_sound: Optional[AgentToolSoundOverride] = None
    # Behaviour in simulated (test) runs; None = the default policy.
    simulation: Optional[AgentToolSimulation] = Field(default=None, discriminator="mode")
    created_at: str
    updated_at: str


class AgentToolCreateParams(_SpekoModel):
    name: str
    description: str
    parameters: dict[str, Any]
    source: AgentToolSourceCreate = Field(discriminator="kind")
    # Spoken lead-in behavior before the tool executes. Defaults to `auto`.
    pre_tool_speech: Optional[ChatToolPreToolSpeech] = None
    tool_sound: Optional[AgentToolSoundOverride] = None
    # Omit for the default policy; see ``AgentToolSimulation``.
    simulation: Optional[AgentToolSimulation] = Field(default=None, discriminator="mode")


class AgentToolUpdateParams(_SpekoModel):
    description: Optional[str] = None
    parameters: Optional[dict[str, Any]] = None
    source: Optional[AgentToolSourceUpdate] = Field(default=None, discriminator="kind")
    pre_tool_speech: Optional[ChatToolPreToolSpeech] = None
    # Explicit None is meaningful on update: it clears the override and returns
    # the tool to the agent-wide sound.
    tool_sound: Optional[AgentToolSoundOverride] = None
    # Explicit None clears the override and returns the tool to the default
    # simulated-run policy.
    simulation: Optional[AgentToolSimulation] = Field(default=None, discriminator="mode")


class AgentCallListEntry(_SpekoSnakeModel):
    id: str
    call_id: str
    resource_uri: str
    agent_id: str
    status: str
    kind: str
    room_name: Optional[str] = None
    language: str
    created_at: str
    ended_at: Optional[str] = None
    duration_seconds: Optional[float] = None
    recording_status: Optional[str] = None


class AgentCallListPage(_SpekoSnakeModel):
    calls: list[AgentCallListEntry]
    # Mirror of `calls` kept for wire parity with the REST response.
    entries: list[AgentCallListEntry] = Field(default_factory=list)
    next_cursor: Optional[str] = None


# --- Calls ----------------------------------------------------------------------
# Wire shapes from platform-next apps/server/src/http/telephony.ts,
# telephony/callbacks.ts and sessions/call-report.ts.


class CallLeg(_SpekoModel):
    id: str
    direction: Literal["inbound", "outbound"]
    role: Literal["primary", "transfer", "consult"]
    status: str
    to: str
    from_: str = Field(alias="from")
    transport: str
    capability_revision: str
    answered_at: Optional[str] = None
    ended_at: Optional[str] = None
    end_reason: Optional[str] = None
    billable_seconds: Optional[int] = None
    charge_micro_usd: Optional[str] = None


class Call(_SpekoModel):
    """GET /v1/calls/:id. Read the transcript with sessions.transcript(session_id),
    the report with calls.report(id) and the recording with calls.recording(id)."""

    id: str
    # The agent session; the id sessions.* takes. None on a call with no agent.
    session_id: Optional[str] = None
    direction: Literal["inbound", "outbound"]
    agent_id: Optional[str] = None
    status: Literal["active", "ended"]
    created_at: str
    ended_at: Optional[str] = None
    legs: list[CallLeg]


class CallEvent(_SpekoModel):
    leg_id: str
    source: Literal["carrier", "edge"]
    type: str
    occurred_at: str
    # Whether the event changed the leg's state.
    applied: bool


class CallEventsResult(_SpekoModel):
    events: list[CallEvent]


class WarmTransfer(_SpekoModel):
    id: str
    call_id: str
    mode: Literal["warm"]
    to: str
    status: Literal[
        "dialing", "ringing", "bridging", "bridged", "cancelling", "cancelled", "failed", "ended"
    ]
    answered_at: Optional[str] = None
    bridged_at: Optional[str] = None
    ended_at: Optional[str] = None
    end_reason: Optional[str] = None
    created_at: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    # The next destination's transfer, when this one moved on.
    next_transfer_id: Optional[str] = None
    fallback: Optional[dict[str, Any]] = None


ScheduledCallbackStatus = Literal["scheduled", "dispatched", "cancelled", "failed"]


class ScheduledCallback(_SpekoModel):
    id: str
    source_session_id: Optional[str] = None
    created_session_id: Optional[str] = None
    agent_id: Optional[str] = None
    to: str
    from_: Optional[str] = Field(default=None, alias="from")
    scheduled_at: str
    status: str
    reason: Optional[str] = None
    instructions: Optional[str] = None
    summary: Optional[str] = None
    failure_cause: Optional[str] = None
    attempted_at: Optional[str] = None
    dispatched_at: Optional[str] = None
    cancelled_at: Optional[str] = None
    created_at: str
    updated_at: str


class CallReportTranscript(_SpekoSnakeModel):
    entries: list[Any] = Field(default_factory=list)


class CallReport(_SpekoSnakeModel):
    call_id: str
    session_id: str
    summary: str
    outcome: str
    outcome_label: Optional[str] = None
    analysis_status: str
    structured_data: dict[str, Any] = Field(default_factory=dict)
    # Caller-defined extraction values, keyed by field name.
    custom_data: Any = None
    criteria_results: Any = None
    transcript: CallReportTranscript
    created_at: str


class CallReportPending(_SpekoSnakeModel):
    """finalize_report while the report is being built (HTTP 202)."""

    session_id: str
    status: Literal["pending"]
    # When the report is due.
    available_at: str


FinalizeCallReportResult = Union[CallReport, CallReportPending]


class CallRecording(_SpekoModel):
    url: str


class WebJoinParams(_SpekoModel):
    # Display name other participants (and transcripts) see for the joiner.
    display_name: Optional[str] = None


class WebJoinResult(_SpekoModel):
    # LiveKit access token for the live call's room. Mint at click time —
    # short TTL.
    token: str
    # Public LiveKit URL the browser connects to.
    url: str
    # Participant identity minted for this join (unique per join).
    identity: str
    room_name: str
    # ISO timestamp the token stops being accepted for NEW connections.
    expires_at: str


class CallListenCredentials(WebJoinResult):
    """What calls.listen() returns: a receive-only credential for one live
    call. identity starts with "listen-". expires_at is 60 seconds after the
    mint and limits new connections only."""


CallMessageMode = Literal["respond", "context", "instruct"]


class SendCallMessageParams(_SpekoModel):
    # 1-4000 characters; an 'instruct' message is at most 1000.
    text: str
    # 'respond' (default): the agent tells the caller at the next gap in the
    # conversation. 'context': added to the agent's context only. 'instruct':
    # steer the agent; it follows the instruction for the rest of the call,
    # never speaks it, and a later one wins where two conflict (at most 20
    # per call).
    mode: Optional[CallMessageMode] = None


class SendCallMessageResult(_SpekoSnakeModel):
    ok: Literal[True]
    status: Literal["sent"]
    message_id: str
    mode: CallMessageMode


class EndCallResult(_SpekoSnakeModel):
    ok: Literal[True]
    # 'ending' when teardown was requested; 'ended' when the session had
    # nothing to tear down; 'already_ended' when it was over.
    status: Literal["ending", "ended", "already_ended"]
    ended_at: Optional[str] = None


class BlindTransferParams(_SpekoModel):
    # E.164 destination.
    to: str


class WarmTransferDestination(_SpekoModel):
    to: str
    label: Optional[str] = None
    # False bridges the party into the call when it answers, without the
    # agent screening it first. Overrides the request-level screening.
    screening: Optional[bool] = None
    screening_prompt: Optional[str] = None
    summary: Optional[str] = None
    metadata: Optional[dict[str, Any]] = None

    @model_serializer(mode="wrap")
    def _omit_null_screening(self, handler: Any) -> Any:
        # The cell takes an absent key or a boolean; null is a 400.
        data = handler(self)
        if isinstance(data, dict) and data.get("screening", False) is None:
            data.pop("screening")
        return data


class WarmTransferFallback(_SpekoModel):
    strategy: Optional[Literal["return_to_assistant", "take_message", "end_call"]] = None
    message: Optional[str] = None
    take_message_prompt: Optional[str] = None
    hold_audio_url: Optional[str] = None


class WarmTransferVoicemailDetection(_SpekoModel):
    mode: Optional[Literal["agent", "amd", "disabled"]] = None
    enabled: Optional[bool] = None
    # 1 to 60.
    timeout_seconds: Optional[float] = None


class WarmTransferParams(_SpekoModel):
    to: Optional[str] = None
    # Tried in order (1 to 10), then fallback.
    destinations: Optional[list[WarmTransferDestination]] = None
    from_: Optional[str] = Field(default=None, alias="from")
    # False bridges each destination in directly, without agent screening. A
    # call that cannot screen is refused with WARM_TRANSFER_SCREENING_UNSUPPORTED
    # unless this is False.
    screening: Optional[bool] = None
    screening_prompt: Optional[str] = None
    summary: Optional[str] = None
    # 1 to 120 seconds.
    ringing_timeout: Optional[float] = None
    wait_until_answered: Optional[bool] = None
    fallback: Optional[WarmTransferFallback] = None
    voicemail_detection: Optional[WarmTransferVoicemailDetection] = None
    # Echoed on the transfer.
    metadata: Optional[dict[str, Any]] = None

    @model_serializer(mode="wrap")
    def _omit_null_screening(self, handler: Any) -> Any:
        # The cell takes an absent key or a boolean; null is a 400.
        data = handler(self)
        if isinstance(data, dict) and data.get("screening", False) is None:
            data.pop("screening")
        return data


class CancelWarmTransferParams(_SpekoModel):
    reason: Optional[str] = None
    summary: Optional[str] = None
    # False stops the destination list, which then applies its fallback.
    try_next: Optional[bool] = None
    voicemail_detected: Optional[bool] = None


class CancelScheduledCallbackParams(_SpekoModel):
    reason: Optional[str] = None


# --- Workspace webhooks ---------------------------------------------------------

# Two families of event, both subscribable on a workspace endpoint.
#
# The `call.pre_call` / `call.status` / `call.report` / `call.analysis` /
# `call.recording` five describe one AI *voice session* as it progresses. The
# rest are programmable-voice control events describing a human call leg by leg;
# their payload carries `call_id`, `control_id` (null for call-scoped events),
# `event_id` and `occurred_at` alongside the event's own fields.
#
# Only `call.report`, `call.analysis` and `call.recording` are retried on
# delivery failure. Control events are one-shot: they are a live projection of
# the `call_event` history, which stays readable over the API, so a redelivery
# would arrive too late to be worth anything.
WorkspaceWebhookEventType = Literal[
    "call.pre_call",
    "call.status",
    "call.report",
    "call.analysis",
    "call.recording",
    "call.initiated",
    "call.ringing",
    "call.answered",
    "call.bridged",
    "call.hold",
    "call.unhold",
    "call.mute",
    "call.unmute",
    "call.dtmf.sent",
    "call.transfer.initiated",
    "call.transfer.completed",
    "call.transfer.failed",
    "call.leg.hangup",
    "call.hangup",
    "sms.received",
    "sms.accepted",
    "sms.sent",
    "sms.delivered",
    "sms.delivery_failed",
    "sms.delivery_unconfirmed",
    "sms.submission_unknown",
    "sms.opted_out",
    "sms.opted_in",
]

WebhookEventType = Literal[
    "call.pre_call",
    "call.status",
    "call.report",
    "call.analysis",
    "call.recording",
    "call.initiated",
    "call.ringing",
    "call.answered",
    "call.bridged",
    "call.hold",
    "call.unhold",
    "call.mute",
    "call.unmute",
    "call.dtmf.sent",
    "call.transfer.initiated",
    "call.transfer.completed",
    "call.transfer.failed",
    "call.leg.hangup",
    "call.hangup",
    "imessage.received",
    "imessage.reaction_received",
    "imessage.sent",
    "imessage.delivered",
    "imessage.delivery_failed",
    "sms.received",
    "sms.accepted",
    "sms.sent",
    "sms.delivered",
    "sms.delivery_failed",
    "sms.delivery_unconfirmed",
    "sms.submission_unknown",
    "sms.opted_out",
    "sms.opted_in",
]

WebhookDeliveryStatus = Literal[
    "pending", "delivering", "succeeded", "failed", "cancelled", "expired"
]


class WebhookEndpointAuthHeaderInput(_SpekoModel):
    name: str
    # Write-only plaintext. The server encrypts it and never returns it.
    value: str


class WebhookEndpointAuthHeaderUpdate(_SpekoModel):
    name: str
    # Supply to set or rotate; omit to retain the stored value for this
    # header name.
    value: Optional[str] = None


class WebhookEndpointInput(_SpekoModel):
    name: str
    url: str
    events: list[WorkspaceWebhookEventType]
    # Defaults to True. When False, agent_ids must contain at least one agent.
    all_agents: Optional[bool] = None
    agent_ids: Optional[list[str]] = None
    filter_tags: Optional[dict[str, str]] = None
    headers: Optional[dict[str, str]] = None
    auth_headers: Optional[list[WebhookEndpointAuthHeaderInput]] = None
    timeout_ms: Optional[int] = None
    signing_secret_source: Optional[Literal["workspace", "custom"]] = None
    # Write-only. Required when signing_secret_source is custom.
    signing_secret: Optional[str] = None
    extraction_fields: Optional[list[AgentExtractionField]] = None
    content_mode: Optional[Literal["full", "metadata_only"]] = None


class WebhookEndpointUpdate(_SpekoModel):
    name: Optional[str] = None
    url: Optional[str] = None
    events: Optional[list[WorkspaceWebhookEventType]] = None
    all_agents: Optional[bool] = None
    agent_ids: Optional[list[str]] = None
    filter_tags: Optional[dict[str, str]] = None
    headers: Optional[dict[str, str]] = None
    auth_headers: Optional[list[WebhookEndpointAuthHeaderUpdate]] = None
    timeout_ms: Optional[int] = None
    signing_secret_source: Optional[Literal["workspace", "custom"]] = None
    signing_secret: Optional[str] = None
    extraction_fields: Optional[list[AgentExtractionField]] = None
    content_mode: Optional[Literal["full", "metadata_only"]] = None


class WebhookEndpointAuthHeaderStatus(_SpekoModel):
    name: str
    configured: Literal[True]


class WebhookEndpoint(_SpekoModel):
    id: str
    name: str
    url: str
    events: list[WorkspaceWebhookEventType]
    all_agents: bool
    agent_ids: list[str] = Field(default_factory=list)
    filter_tags: dict[str, str] = Field(default_factory=dict)
    headers: dict[str, str] = Field(default_factory=dict)
    auth_headers: list[WebhookEndpointAuthHeaderStatus] = Field(default_factory=list)
    timeout_ms: int
    signing_secret_source: Literal["workspace", "custom"]
    has_custom_signing_secret: bool
    extraction_fields: list[AgentExtractionField] = Field(default_factory=list)
    content_mode: Literal["full", "metadata_only"] = "full"
    legacy_managed: bool = False
    created_at: str
    updated_at: str


class WebhookDelivery(_SpekoModel):
    id: str
    event_id: str
    endpoint_id: str
    endpoint_name: str
    endpoint_kind: Literal["workspace", "imessage"]
    endpoint_deleted: bool = False
    event: WebhookEventType
    session_id: Optional[str] = None
    agent_id: Optional[str] = None
    webhook_tags: dict[str, str] = Field(default_factory=dict)
    status: WebhookDeliveryStatus
    attempts: int
    http_status: Optional[int] = None
    error: Optional[str] = None
    occurred_at: str
    expires_at: str
    delivered_at: Optional[str] = None
    created_at: str
    # False for provider-retried iMessage subscriber deliveries.
    can_redeliver: bool = True


class WebhookDeliveryEndpointOption(_SpekoModel):
    id: str
    name: str
    kind: Literal["workspace", "imessage"]
    deleted: bool = False


class WebhookDeliveryPage(_SpekoModel):
    data: list[WebhookDelivery]
    next_cursor: Optional[str] = None
    endpoint_options: list[WebhookDeliveryEndpointOption] = Field(default_factory=list)


class WebhookDeliveryAttempt(_SpekoModel):
    id: str
    attempt_number: int
    trigger: Literal["automatic", "manual"]
    request_url: str
    request_headers: dict[str, str] = Field(default_factory=dict)
    request_body: dict[str, Any] = Field(default_factory=dict)
    response_status: Optional[int] = None
    response_body: Optional[str] = None
    response_truncated: bool = False
    duration_ms: float
    error: Optional[str] = None
    created_at: str


class WebhookDeliveryDetail(_SpekoModel):
    id: str
    event_id: str
    endpoint_id: str
    endpoint_name: str
    endpoint_kind: Literal["workspace", "imessage"]
    endpoint_deleted: bool = False
    event: WebhookEventType
    session_id: Optional[str] = None
    agent_id: Optional[str] = None
    webhook_tags: dict[str, str] = Field(default_factory=dict)
    status: WebhookDeliveryStatus
    attempt_count: int
    http_status: Optional[int] = None
    error: Optional[str] = None
    occurred_at: str
    expires_at: str
    delivered_at: Optional[str] = None
    created_at: str
    can_redeliver: bool = True
    request_payload: dict[str, Any] = Field(default_factory=dict)
    attempts: list[WebhookDeliveryAttempt] = Field(default_factory=list)


class WebhookRedeliverResult(_SpekoModel):
    delivered: bool
    http_status: Optional[int] = None
    error: Optional[str] = None


# --- Knowledge bases ------------------------------------------------------------


class KnowledgeBaseRow(_SpekoModel):
    id: str
    organization_id: str
    agent_id: str
    name: str
    description: Optional[str] = None
    embedding_model: str
    document_count: int
    chunk_count: int
    created_at: str
    updated_at: str


class KnowledgeBaseCreateParams(_SpekoModel):
    agent_id: str
    name: str
    description: Optional[str] = None


KnowledgeBaseDocumentStatus = Literal["pending", "processing", "ready", "failed"]


class KnowledgeBaseDocumentRow(_SpekoModel):
    id: str
    knowledge_base_id: str
    filename: str
    content_type: str
    size_bytes: int
    status: KnowledgeBaseDocumentStatus
    error_message: Optional[str] = None
    chunk_count: int = 0
    metadata: Optional[dict[str, Any]] = None
    created_at: str
    updated_at: str
    ingested_at: Optional[str] = None


class KnowledgeBaseDocumentCreateParams(_SpekoModel):
    filename: str
    # MIME type. Currently the ingest pipeline accepts text/plain and
    # text/markdown (plus text/x-markdown, application/x-markdown).
    content_type: str
    size_bytes: int
    metadata: Optional[dict[str, Any]] = None


class KnowledgeBaseDocumentUploadSpec(_SpekoModel):
    # Signed GCS URL valid for expires_in_seconds from issuance.
    url: str
    method: Literal["PUT"]
    # Headers that MUST be sent on the PUT (Content-Type, length-range, etc.).
    headers: dict[str, str]
    expires_in_seconds: int


class KnowledgeBaseDocumentCreateResult(_SpekoModel):
    document: KnowledgeBaseDocumentRow
    upload: KnowledgeBaseDocumentUploadSpec


class KnowledgeBaseDocumentUploadParams(_SpekoModel):
    """Convenience parameter shape for ``knowledge_bases.upload_document``.
    The wrapper computes ``size_bytes`` from ``data`` automatically."""

    filename: str
    content_type: str
    data: bytes
    metadata: Optional[dict[str, Any]] = None


# --- SMS messaging -------------------------------------------------------------

SmsMessageStatus = Literal[
    "queued",
    "scheduled",
    "submitting",
    "accepted",
    "sent",
    "delivered",
    "delivery_failed",
    "delivery_unconfirmed",
    "rejected",
    "submission_unknown",
    "canceled",
    "received",
]
SmsMessageDirection = Literal["inbound", "outbound"]
SmsMessageOrigin = Literal["api", "dashboard", "agent_tool", "agent_auto_reply", "telnyx"]
SmsConsentSource = Literal["inbound", "api", "keyword", "webform", "paper", "verbal", "import"]


class SmsSegmentEstimate(_SpekoSnakeModel):
    encoding: Literal["gsm7", "ucs2"]
    segments: int
    units: int
    per_segment: int


class SmsMessage(_SpekoSnakeModel):
    id: str
    conversation_id: str
    batch_id: Optional[str] = None
    # The workspace number of the conversation, for inbound and outbound messages alike.
    phone_number_id: Optional[str] = None
    from_phone_number_id: str
    # The agent handling the conversation when the message was written. Never changes.
    agent_id: Optional[str] = None
    direction: SmsMessageDirection
    origin: SmsMessageOrigin
    from_: str = Field(alias="from")
    to: str
    text: Optional[str] = None
    campaign_id: Optional[str] = None
    brand_id: Optional[str] = None
    campaign_snapshot: Optional[dict[str, Any]] = None
    consent_id: Optional[str] = None
    consent_basis: Optional[str] = None
    recipient_timezone: Optional[str] = None
    requested_send_at: Optional[str] = None
    effective_send_at: Optional[str] = None
    terminal_at: Optional[str] = None
    status: SmsMessageStatus
    provider_status: Optional[str] = None
    encoding: Optional[Literal["gsm7", "ucs2"]] = None
    estimated_segments: int
    segment_count: int
    estimated: SmsSegmentEstimate
    charged_micro_usd: str
    provider_cost_micro_usd: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    error: Optional[dict[str, Any]] = None
    created_at: str
    updated_at: str


class SmsSendParams(_SpekoSnakeModel):
    from_phone_number_id: str
    to: str
    text: str
    send_at: Optional[str] = None
    consent_id: Optional[str] = None
    recipient_timezone: Optional[str] = None
    metadata: Optional[dict[str, Any]] = None
    # Sent from one agent's inbox: refused with 409 SMS_THREAD_AGENT_CHANGED unless that agent
    # still handles the conversation.
    expected_agent_id: Optional[str] = None


class SmsConversationSendParams(_SpekoSnakeModel):
    text: str
    send_at: Optional[str] = None
    consent_id: Optional[str] = None
    recipient_timezone: Optional[str] = None
    metadata: Optional[dict[str, Any]] = None
    # Sent from one agent's inbox: refused with 409 SMS_THREAD_AGENT_CHANGED unless that agent
    # still handles the conversation.
    expected_agent_id: Optional[str] = None


class SmsBatchRecipient(_SpekoSnakeModel):
    to: str
    text: str
    consent_id: Optional[str] = None
    recipient_timezone: Optional[str] = None
    metadata: Optional[dict[str, Any]] = None


class SmsBatchCreateParams(_SpekoSnakeModel):
    from_phone_number_id: str
    recipients: list[SmsBatchRecipient]
    send_at: Optional[str] = None


class SmsBatch(_SpekoSnakeModel):
    id: str
    from_phone_number_id: str
    status: Literal[
        "queued",
        "scheduled",
        "processing",
        "completed",
        "partially_failed",
        "failed",
        "canceled",
    ]
    requested_send_at: Optional[str] = None
    total_count: int
    accepted_count: int
    rejected_count: int
    delivered_count: int
    failed_count: int
    canceled_at: Optional[str] = None
    completed_at: Optional[str] = None
    created_at: str
    updated_at: str


class SmsConversation(_SpekoSnakeModel):
    id: str
    phone_number_id: str
    remote_phone_number: str
    campaign_id: Optional[str] = None
    campaign_snapshot: Optional[dict[str, Any]] = None
    status: Literal["open", "closed", "spam"]
    automation_status: Literal["disabled", "enabled", "paused"]
    assigned_user_id: Optional[str] = None
    # The agent handling the conversation: the pin when set, else the phone number's agent.
    assigned_agent_id: Optional[str] = None
    # An agent pinned to this conversation. None follows the phone number's agent.
    agent_override_id: Optional[str] = None
    unread_count: int
    recipient_timezone: Optional[str] = None
    last_inbound_at: Optional[str] = None
    last_outbound_at: Optional[str] = None
    last_message_at: str
    content_redacted_at: Optional[str] = None
    created_at: str
    updated_at: str


class SmsConversationUpdate(_SpekoSnakeModel):
    status: Optional[Literal["open", "closed", "spam"]] = None
    assigned_user_id: Optional[str] = None
    # Pins an agent to the conversation. An explicit None removes the pin.
    assigned_agent_id: Optional[str] = None
    automation_status: Optional[Literal["disabled", "enabled", "paused"]] = None
    recipient_timezone: Optional[str] = None
    # Sent from one agent's inbox: refused with 409 SMS_THREAD_AGENT_CHANGED unless that agent
    # still handles the conversation.
    expected_agent_id: Optional[str] = None


class SmsConversationNote(_SpekoSnakeModel):
    id: str
    conversation_id: str
    body: Optional[str] = None
    created_by_user_id: str
    redacted_at: Optional[str] = None
    created_at: str


class SmsConsentInput(_SpekoSnakeModel):
    recipient: str
    campaign_id: str
    source: SmsConsentSource
    proof_reference: Optional[str] = None
    proof: Optional[str] = None
    timezone: Optional[str] = None
    captured_at: Optional[str] = None
    expires_at: Optional[str] = None
    metadata: Optional[dict[str, Any]] = None


class SmsConsent(_SpekoSnakeModel):
    id: str
    recipient: str
    campaign_id: str
    status: Literal["active", "revoked", "expired"]
    source: SmsConsentSource
    proof_reference: Optional[str] = None
    proof_hash: Optional[str] = None
    timezone: Optional[str] = None
    captured_at: str
    expires_at: Optional[str] = None
    revoked_at: Optional[str] = None
    revoked_reason: Optional[str] = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class SmsSuppression(_SpekoSnakeModel):
    id: str
    recipient: str
    status: Literal["suppressed", "lifted"]
    keyword: Optional[str] = None
    source_phone_number_id: Optional[str] = None
    source_message_provider_id: Optional[str] = None
    suppressed_at: str
    lifted_at: Optional[str] = None
    updated_at: str


class SmsSettings(_SpekoSnakeModel):
    messaging_profile_id: Optional[str] = None
    messaging_profile_status: str
    webhook_config_version: int
    opt_out_config_version: int
    help_message: str
    opt_out_message: str
    opt_in_message: str
    retention_days: int
    quiet_hours_start: str
    quiet_hours_end: str
    default_timezone: Optional[str] = None
    default_automation_enabled: bool
    last_synced_at: Optional[str] = None
    last_error: Optional[str] = None
    updated_at: str


class SmsSettingsUpdate(_SpekoSnakeModel):
    help_message: Optional[str] = None
    opt_out_message: Optional[str] = None
    opt_in_message: Optional[str] = None
    retention_days: Optional[int] = None
    quiet_hours_start: Optional[str] = None
    quiet_hours_end: Optional[str] = None
    default_timezone: Optional[str] = None
    default_automation_enabled: Optional[bool] = None


class SmsStreamEvent(_SpekoSnakeModel):
    event: str
    id: Optional[str] = None
    message_id: str
    conversation_id: str
    status: SmsMessageStatus
    occurred_at: str

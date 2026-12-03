"""Contract tests: fixtures against the copied relayapi spec and the cell schema
field lists, and the bodies the SDK sends against the spec."""

import json
from pathlib import Path

import pytest
import respx

from spekoai import (
    AvailablePhoneNumber,
    Call,
    CallEvent,
    CallLeg,
    CallReport,
    CallReportPending,
    CompleteResult,
    EndCallResult,
    PbxNumber,
    PhoneNumberKybOverview,
    PhoneNumberOrder,
    PhoneNumberRow,
    ScheduledCallback,
    Speko,
    TranscribeResult,
    UsageSummary,
    VoiceDialResult,
    WarmTransfer,
)
from tests.fixtures import cell, router

SPEC = json.loads((Path(__file__).parent / "fixtures" / "relayapi-openapi.json").read_text())
SCHEMAS = SPEC["components"]["schemas"]
API = "https://api.test"
ROUTER = "https://router.test"


def resolve(schema):
    ref = schema.get("$ref")
    if not isinstance(ref, str):
        return schema
    return resolve(SCHEMAS[ref.replace("#/components/schemas/", "")])


def validate(value, schema, path="$"):
    """A small JSON Schema check: refs, oneOf with a discriminator, types,
    enums, required and closed objects."""
    schema = resolve(schema)
    one_of = schema.get("oneOf")
    if one_of:
        discriminator = schema.get("discriminator")
        if discriminator and isinstance(value, dict):
            ref = discriminator["mapping"].get(str(value.get(discriminator["propertyName"])))
            if not ref:
                return [f"{path}: no oneOf branch"]
            return validate(value, {"$ref": ref}, path)
        matches = [b for b in one_of if not validate(value, b, path)]
        return [] if len(matches) == 1 else [f"{path}: matches {len(matches)} oneOf branches"]
    errors = []
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} not in enum")
    kind = schema.get("type")
    if kind == "object":
        if not isinstance(value, dict):
            return [f"{path}: not an object"]
        properties = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}.{key}: required")
        for key, child in value.items():
            if key not in properties:
                if schema.get("additionalProperties") is False:
                    errors.append(f"{path}.{key}: not allowed")
                continue
            errors.extend(validate(child, properties[key], f"{path}.{key}"))
    elif kind == "array":
        if not isinstance(value, list):
            return [f"{path}: not an array"]
        for i, item in enumerate(value):
            errors.extend(validate(item, schema["items"], f"{path}[{i}]"))
    elif kind == "string" and not isinstance(value, str):
        errors.append(f"{path}: not a string")
    elif kind == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
        errors.append(f"{path}: not an integer")
    elif kind == "number" and (not isinstance(value, (int, float)) or isinstance(value, bool)):
        errors.append(f"{path}: not a number")
    elif kind == "boolean" and not isinstance(value, bool):
        errors.append(f"{path}: not a boolean")
    return errors


def named(name):
    return {"$ref": f"#/components/schemas/{name}"}


def test_router_fixtures_follow_the_spec():
    assert validate(router.TRANSCRIPTION, named("TranscriptionResponse")) == []
    assert validate(router.LLM_RESPONSE, named("LLMResponse")) == []
    for frame in router.LLM_STREAM:
        assert validate(frame["data"], named(frame["schema"])) == [], frame["event"]
    assert validate(router.ROUTER_ERROR, named("ErrorEnvelope")) == []
    TranscribeResult.model_validate(router.TRANSCRIPTION)
    CompleteResult.model_validate(router.LLM_RESPONSE)


@pytest.fixture
def client():
    c = Speko(api_key="sk_speko_test", base_url=API, router_url=ROUTER)
    yield c
    c.close()


@respx.mock
def test_synthesize_sends_a_speech_request(client):
    route = respx.post(f"{ROUTER}/v1/tts/speech").respond(content=b"\x00\x00")
    client.synthesize(
        "Hello",
        audio={"encoding": "pcm_s16le", "sample_rate_hz": 24000, "channels": 1},
        language="en",
        routing={"mode": "auto", "objective": "latency"},
        provider_options={"cartesia": {"normalization": "auto"}},
    )
    request = route.calls.last.request
    assert validate(json.loads(request.content), named("SpeechRequest")) == []
    assert request.headers["idempotency-key"]
    assert "post" in SPEC["paths"]["/v1/tts/speech"]


@respx.mock
def test_complete_sends_an_llm_request(client):
    route = respx.post(f"{ROUTER}/v1/llm/responses").respond(json=router.LLM_RESPONSE)
    client.complete(
        input=[{"type": "message", "role": "user", "content": [{"type": "text", "text": "Hi"}]}],
        max_output_tokens=64,
        tools=[{"name": "lookup", "parameters": {"type": "object"}}],
        idempotency_key="key-1",
    )
    request = route.calls.last.request
    body = json.loads(request.content)
    assert body["stream"] is False
    assert validate(body, named("LLMRequest")) == []
    assert request.headers["idempotency-key"] == "key-1"


@respx.mock
def test_transcribe_sends_the_request_part_then_audio(client):
    route = respx.post(f"{ROUTER}/v1/stt/transcriptions").respond(json=router.TRANSCRIPTION)
    result = client.transcribe(
        router.empty_wav(), language="en", diarization=True, keywords=["Speko"]
    )
    assert result.text == "hello world"
    request = route.calls.last.request
    raw = request.content
    request_at = raw.index(b'name="request"')
    audio_at = raw.index(b'name="audio"')
    assert request_at < audio_at
    part = raw[request_at:audio_at]
    payload = json.loads(part[part.index(b"{") : part.rindex(b"}") + 1])
    assert payload == {"language": "en", "options": {"diarization": True, "keywords": ["Speko"]}}
    assert validate(payload, named("TranscriptionRequest")) == []
    assert request.headers["idempotency-key"]


CELL_CASES = [
    ("Call", cell.CALL, Call),
    ("Leg", cell.CALL_LEG, CallLeg),
    ("Transfer", cell.WARM_TRANSFER, WarmTransfer),
    ("PhoneSession", cell.PHONE_SESSION, VoiceDialResult),
    ("CallEvent", cell.CALL_EVENT, CallEvent),
    ("CallbackWire", cell.CALLBACK, ScheduledCallback),
    ("CallReportWire", cell.CALL_REPORT, CallReport),
    ("CallReportPendingWire", cell.CALL_REPORT_PENDING, CallReportPending),
    ("SessionEndWire", cell.SESSION_END, EndCallResult),
    ("PhoneNumberWire", cell.PHONE_NUMBER, PhoneNumberRow),
    ("SetupStatus", cell.PHONE_NUMBER["setupStatus"], None),
    ("AvailableNumberWire", cell.AVAILABLE_NUMBER, AvailablePhoneNumber),
    ("NumberOrderWire", cell.PENDING_ORDER, PhoneNumberOrder),
    ("KybOverview", cell.KYB_OVERVIEW, PhoneNumberKybOverview),
    ("Attestation", cell.KYB_OVERVIEW["requiredAttestation"], None),
    ("PbxNumberWire", cell.PBX_NUMBER, PbxNumber),
    ("Usage", cell.USAGE, UsageSummary),
    ("UsageBreakdown", cell.USAGE["breakdown"][0], None),
]


@pytest.mark.parametrize("name,fixture,model", CELL_CASES, ids=[c[0] for c in CELL_CASES])
def test_cell_fixtures_carry_exactly_the_schema_fields(name, fixture, model):
    assert sorted(fixture) == sorted(cell.CELL_SCHEMA_KEYS[name]["keys"])
    if model is not None:
        model.model_validate(fixture)

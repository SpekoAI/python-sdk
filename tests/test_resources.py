import json

import httpx
import pytest
import respx

from spekoai import SpekoApiError, SpekoAuthError, SpekoRateLimitError
from tests.conftest import BASE
from tests.fixtures import cell

AGENT = {
    "id": "ag_1",
    "organizationId": "org_1",
    "name": "Support Bot",
    "systemPrompt": "You help.",
    "voice": None,
    "intent": {"language": "en", "optimizeFor": "latency"},
    "createdAt": "2026-07-01T00:00:00.000Z",
    "updatedAt": "2026-07-01T00:00:00.000Z",
}

# GET /v1/agents serializes list items: no systemPrompt, promptVariables or
# extractionFields, plus the creator.
AGENT_LIST_ITEM = {key: value for key, value in AGENT.items() if key != "systemPrompt"} | {
    "createdBy": {"id": "user_1", "name": None, "email": "dev@example.com"}
}

PHONE_NUMBER = cell.PHONE_NUMBER


@respx.mock
def test_agents_crud_paths(speko):
    respx.get(f"{BASE}/v1/agents").respond(json=[AGENT_LIST_ITEM])
    respx.post(f"{BASE}/v1/agents").respond(json=AGENT)
    respx.get(f"{BASE}/v1/agents/ag_1").respond(json=AGENT)
    respx.patch(f"{BASE}/v1/agents/ag_1").respond(json=AGENT)
    respx.delete(f"{BASE}/v1/agents/ag_1").respond(json={"deleted": True})

    agents = speko.agents.list()
    assert agents[0].intent.optimize_for == "latency"
    assert agents[0].created_by is not None
    assert agents[0].created_by.email == "dev@example.com"

    created = speko.agents.create(
        {
            "name": "Support Bot",
            "system_prompt": "You help.",
            "intent": {"language": "en", "optimize_for": "latency"},
        }
    )
    assert created.id == "ag_1"
    sent = json.loads(respx.routes[1].calls.last.request.content)
    assert sent == {
        "name": "Support Bot",
        "systemPrompt": "You help.",
        "intent": {"language": "en", "optimizeFor": "latency"},
    }

    speko.agents.get("ag_1")
    speko.agents.update("ag_1", {"voice": "sophia"})
    assert json.loads(respx.routes[3].calls.last.request.content) == {"voice": "sophia"}
    assert speko.agents.delete("ag_1") is True


@respx.mock
def test_agent_outbound_dtmf_round_trips(speko):
    respx.post(f"{BASE}/v1/agents").respond(json={**AGENT, "outboundDtmf": "8w2"})
    patch = respx.patch(f"{BASE}/v1/agents/ag_1").respond(json=AGENT)

    created = speko.agents.create(
        {
            "name": "Support Bot",
            "system_prompt": "You help.",
            "intent": {"language": "en"},
            "outbound_dtmf": "8w2",
        }
    )
    assert created.outbound_dtmf == "8w2"
    assert json.loads(respx.routes[0].calls.last.request.content)["outboundDtmf"] == "8w2"

    speko.agents.update("ag_1", {"outbound_dtmf": None})
    assert json.loads(patch.calls.last.request.content) == {"outboundDtmf": None}


@respx.mock
def test_agent_attach_detach_phone_number(speko):
    route = respx.patch(f"{BASE}/v1/phone-numbers/pn_1").respond(json=PHONE_NUMBER)

    speko.agents.attach_phone_number("ag_1", "pn_1")
    assert json.loads(route.calls.last.request.content) == {"agentId": "ag_1"}

    speko.agents.detach_phone_number("pn_1")
    assert json.loads(route.calls.last.request.content) == {"agentId": None}


@respx.mock
def test_phone_number_update_explicit_none_unlinks(speko):
    route = respx.patch(f"{BASE}/v1/phone-numbers/pn_1").respond(json=PHONE_NUMBER)
    speko.phone_numbers.update("pn_1", {"agent_id": None, "label": "Sales"})
    assert json.loads(route.calls.last.request.content) == {"agentId": None, "label": "Sales"}


@respx.mock
def test_phone_number_search_query_params(speko):
    route = respx.get(f"{BASE}/v1/phone-numbers/available").respond(
        json=[cell.AVAILABLE_NUMBER]
    )
    results = speko.phone_numbers.search_available(area_code="415", contains="55", limit=5)
    assert results[0].locality == "San Francisco"
    assert results[0].setup_price_micro_usd == "1000000"
    params = dict(route.calls.last.request.url.params)
    assert params == {"areaCode": "415", "contains": "55", "limit": "5"}


@respx.mock
def test_phone_number_create_returns_the_order_and_sends_the_key(speko):
    route = respx.post(f"{BASE}/v1/phone-numbers").respond(status_code=202, json=cell.PENDING_ORDER)
    order = speko.phone_numbers.create(
        {
            "e164": "+14155550123",
            "agent_id": "agent_1",
            "expected_setup_price_micro_usd": "1000000",
            "expected_monthly_price_micro_usd": "2000000",
        },
        idempotency_key="buy-1",
    )
    assert order.status == "pending"
    request = route.calls.last.request
    assert json.loads(request.content) == {
        "e164": "+14155550123",
        "agentId": "agent_1",
        "expectedSetupPriceMicroUsd": "1000000",
        "expectedMonthlyPriceMicroUsd": "2000000",
    }
    assert request.headers["idempotency-key"] == "buy-1"

    speko.phone_numbers.create({"e164": "+14155550123"})
    assert "idempotency-key" not in route.calls.last.request.headers

    respx.get(f"{BASE}/v1/phone-numbers/orders/order_1").respond(json=cell.COMPLETED_ORDER)
    done = speko.phone_numbers.get_order("order_1")
    assert (done.status, done.phone_number_id) == ("completed", "pn_2")


@respx.mock
def test_phone_number_import(speko):
    # A fresh import answers 200 with no verification until one is started.
    route = respx.post(f"{BASE}/v1/phone-numbers/import").respond(
        status_code=200, json={**cell.PBX_NUMBER, "verified": False, "verification": None}
    )
    result = speko.phone_numbers.import_number({"e164": "+442071234567", "agent_id": "agent_1"})
    assert result.verification is None
    assert json.loads(route.calls.last.request.content) == {
        "e164": "+442071234567",
        "agentId": "agent_1",
    }


@respx.mock
def test_agent_tools_available_flag(speko):
    tool_row = {
        "id": "tool_1",
        "agentId": "ag_1",
        "name": "lookup",
        "description": "Look up an order",
        "parameters": {"type": "object"},
        "source": {"kind": "webhook", "url": "https://x.test/hook", "secretRef": "sr_1"},
        "preToolSpeech": "always",
        "createdAt": "2026-07-01T00:00:00.000Z",
        "updatedAt": "2026-07-01T00:00:00.000Z",
    }
    route = respx.get(f"{BASE}/v1/agents/ag_1/tools").respond(json=[tool_row])

    tools = speko.agents.tools.list("ag_1", available=True)
    assert dict(route.calls.last.request.url.params) == {"available": "1"}
    assert tools[0].source.secret_ref == "sr_1"
    assert tools[0].pre_tool_speech == "always"


@respx.mock
def test_agent_tool_simulation_round_trips(speko):
    from spekoai import (
        AgentToolCreateParams,
        AgentToolSimulationLive,
        AgentToolSimulationMock,
        AgentToolUpdateParams,
    )

    base_row = {
        "id": "tool_1",
        "agentId": "ag_1",
        "name": "get_next_question",
        "description": "Fetch the next question",
        "parameters": {"type": "object"},
        "source": {"kind": "webhook", "url": "https://x.test/hook", "secretRef": "sr_1"},
        "preToolSpeech": "auto",
        "createdAt": "2026-07-01T00:00:00.000Z",
        "updatedAt": "2026-07-01T00:00:00.000Z",
    }
    mock_row = {
        **base_row,
        "simulation": {"mode": "mock", "response": {"question_text": "Start date?"}},
    }
    create_route = respx.post(f"{BASE}/v1/agents/ag_1/tools").respond(json=mock_row)
    row = speko.agents.tools.create(
        "ag_1",
        AgentToolCreateParams(
            name="get_next_question",
            description="Fetch the next question",
            parameters={"type": "object"},
            source={"kind": "webhook", "url": "https://x.test/hook", "secret": "whsec_12345678"},
            simulation=AgentToolSimulationMock(
                mode="mock", response={"question_text": "Start date?"}
            ),
        ),
    )
    sent = json.loads(create_route.calls.last.request.content)
    # The canned response is opaque JSON: its keys are NOT camel-cased.
    assert sent["simulation"] == {"mode": "mock", "response": {"question_text": "Start date?"}}
    assert isinstance(row.simulation, AgentToolSimulationMock)
    assert row.simulation.response == {"question_text": "Start date?"}

    # Mock without a response omits the key; unset rows read back as None.
    create_route.respond(json=base_row)
    row = speko.agents.tools.create(
        "ag_1",
        {
            "name": "x",
            "description": "x",
            "parameters": {},
            "source": {"kind": "inline"},
            "simulation": {"mode": "mock"},
        },
    )
    assert json.loads(create_route.calls.last.request.content)["simulation"] == {"mode": "mock"}
    assert row.simulation is None

    update_route = respx.patch(f"{BASE}/v1/agents/ag_1/tools/tool_1").respond(
        json={**base_row, "simulation": {"mode": "live"}}
    )
    row = speko.agents.tools.update(
        "ag_1", "tool_1", AgentToolUpdateParams(simulation=AgentToolSimulationLive(mode="live"))
    )
    assert json.loads(update_route.calls.last.request.content) == {"simulation": {"mode": "live"}}
    assert isinstance(row.simulation, AgentToolSimulationLive)

    # Explicit None clears the override.
    speko.agents.tools.update("ag_1", "tool_1", {"simulation": None})
    assert json.loads(update_route.calls.last.request.content) == {"simulation": None}


@respx.mock
def test_calls_on_the_telephony_routes(speko):
    respx.get(f"{BASE}/v1/calls/call_1").respond(json=cell.CALL)
    result = speko.calls.get("call_1")
    assert result.session_id == cell.CALL["sessionId"]
    assert result.legs[0].from_ == "+14155550100"

    respx.get(f"{BASE}/v1/calls/call_1/events").respond(json={"events": [cell.CALL_EVENT]})
    assert speko.calls.events("call_1")[0].leg_id == "leg_1"

    respx.get(f"{BASE}/v1/calls/call_1/report").respond(json=cell.CALL_REPORT)
    report = speko.calls.report("call_1")
    assert report.call_id == report.session_id == cell.CALL_REPORT["session_id"]

    finalize = respx.post(f"{BASE}/v1/calls/call_1/report/finalize").respond(
        status_code=202, json=cell.CALL_REPORT_PENDING
    )
    pending = speko.calls.finalize_report("call_1")
    assert pending.status == "pending"
    assert json.loads(finalize.calls.last.request.content) == {}

    blind = respx.post(f"{BASE}/v1/calls/call_1/transfers/blind").respond(json=cell.CALL)
    assert speko.calls.blind_transfer("call_1", {"to": "+12015550199"}).id == "call_1"
    assert json.loads(blind.calls.last.request.content) == {"to": "+12015550199"}

    # The kill switch takes the session id, never the telephony call id.
    session_id = cell.CALL["sessionId"]
    assert session_id != "call_1"
    end_route = respx.post(f"{BASE}/v1/calls/{session_id}/end").respond(json=cell.SESSION_END)
    assert speko.calls.end(session_id).status == "ended"
    assert end_route.called

    warm = respx.post(f"{BASE}/v1/calls/call_1/transfers/warm").respond(json=cell.WARM_TRANSFER)
    speko.calls.warm_transfer(
        "call_1",
        {"destinations": [{"to": "+12015550199", "screening": False}], "screening": False},
    )
    sent_warm = json.loads(warm.calls.last.request.content)
    assert sent_warm["screening"] is False
    assert sent_warm["destinations"][0]["screening"] is False

    # An unset preference (None) is left out: the cell refuses null.
    speko.calls.warm_transfer(
        "call_1", {"destinations": [{"to": "+12015550199", "screening": None}], "screening": None}
    )
    sent_unset = json.loads(warm.calls.last.request.content)
    assert "screening" not in sent_unset
    assert "screening" not in sent_unset["destinations"][0]

    join_route = respx.post(f"{BASE}/v1/calls/sess_1/web-join").respond(
        json={
            "token": "tok",
            "url": "wss://lk.test",
            "identity": "web_1",
            "roomName": "room",
            "expiresAt": "2026-07-01T00:10:00.000Z",
        }
    )
    joined = speko.calls.web_join("sess_1", {"display_name": "Reviewer"})
    assert json.loads(join_route.calls.last.request.content) == {"displayName": "Reviewer"}
    assert joined.room_name == "room"


LISTEN_CREDENTIALS = {
    "token": "tok",
    "url": "wss://media.test",
    "identity": "listen-7f3a",
    "roomName": "room",
    "expiresAt": "2026-07-01T00:01:00.000Z",
}


@respx.mock
def test_calls_listen(speko):
    route = respx.post(f"{BASE}/v1/calls/sess%2F1/listen").respond(json=LISTEN_CREDENTIALS)

    listen = speko.calls.listen("sess/1")

    assert route.call_count == 1
    assert listen.token == "tok"
    assert listen.url == "wss://media.test"
    assert listen.identity == "listen-7f3a"
    assert listen.room_name == "room"
    assert listen.expires_at == "2026-07-01T00:01:00.000Z"


@respx.mock
def test_calls_listen_raises_the_listener_limit_code(speko):
    respx.post(f"{BASE}/v1/calls/sess_1/listen").respond(
        status_code=409,
        json={"error": "Too many listeners", "code": "LISTENER_LIMIT_REACHED"},
    )

    with pytest.raises(SpekoApiError) as exc:
        speko.calls.listen("sess_1")

    assert exc.value.status == 409
    assert exc.value.code == "LISTENER_LIMIT_REACHED"


@respx.mock
async def test_async_calls_listen(aspeko):
    route = respx.post(f"{BASE}/v1/calls/sess%2F1/listen").respond(json=LISTEN_CREDENTIALS)

    listen = await aspeko.calls.listen("sess/1")

    assert route.call_count == 1
    assert listen.identity == "listen-7f3a"
    assert listen.room_name == "room"


@respx.mock
def test_warm_transfer_from_alias(speko):
    route = respx.post(f"{BASE}/v1/calls/sess_1/transfers/warm").respond(json=cell.WARM_TRANSFER)
    transfer = speko.calls.warm_transfer(
        "sess_1", {"to": "+15551234567", "from": "+12015551234", "wait_until_answered": True}
    )
    assert transfer.status == "dialing"
    sent = json.loads(route.calls.last.request.content)
    assert sent == {"to": "+15551234567", "from": "+12015551234", "waitUntilAnswered": True}


@respx.mock
def test_callbacks_list_query(speko):
    route = respx.get(f"{BASE}/v1/callbacks").respond(json={"callbacks": [cell.CALLBACK]})
    callbacks = speko.callbacks.list(status="scheduled", source_session_id="sess_1")
    assert callbacks[0].source_session_id == cell.CALLBACK["sourceSessionId"]
    assert dict(route.calls.last.request.url.params) == {
        "status": "scheduled",
        "sourceSessionId": "sess_1",
    }


@respx.mock
def test_webhook_deliveries_query_mapping(speko):
    route = respx.get(f"{BASE}/v1/webhook-deliveries").respond(
        json={"data": [], "nextCursor": None, "endpointOptions": []}
    )
    page = speko.webhooks.deliveries.list(
        endpoint_id="we_1", event="call.report", from_date="2026-07-01", limit=10
    )
    assert page.next_cursor is None
    assert dict(route.calls.last.request.url.params) == {
        "endpointId": "we_1",
        "event": "call.report",
        "from": "2026-07-01",
        "limit": "10",
    }


@respx.mock
def test_webhooks_list_unwraps_data(speko):
    respx.get(f"{BASE}/v1/webhooks").respond(
        json={
            "data": [
                {
                    "id": "we_1",
                    "name": "reports",
                    "url": "https://x.test/wh",
                    "events": ["call.report"],
                    "allAgents": True,
                    "agentIds": [],
                    "filterTags": {},
                    "headers": {},
                    "authHeaders": [{"name": "Authorization", "configured": True}],
                    "timeoutMs": 10000,
                    "signingSecretSource": "workspace",
                    "hasCustomSigningSecret": False,
                    "extractionFields": [],
                    "legacyManaged": False,
                    "createdAt": "2026-07-01T00:00:00.000Z",
                    "updatedAt": "2026-07-01T00:00:00.000Z",
                }
            ]
        }
    )
    endpoints = speko.webhooks.list()
    assert endpoints[0].auth_headers[0].name == "Authorization"


@respx.mock
def test_voice_dial_wire_shape(speko):
    route = respx.post(f"{BASE}/v1/sessions/phone").respond(
        json=cell.PHONE_SESSION
    )
    result = speko.voice.dial(
        {
            "to": "+12015551234",
            "agent_id": "ag_1",
            "variables": {"customer": "Mr. Lee"},
            "turn_handling": {"greet_first": False},
            "max_duration_seconds": 600,
            "stt_options": {"keywords": ["Lee"]},
            "run_mode": "s2s",
        }
    )
    assert result.call_id == "call_1"
    assert result.from_ == "+14155550100"
    sent = json.loads(route.calls.last.request.content)
    assert sent == {
        "to": "+12015551234",
        "agentId": "ag_1",
        "variables": {"customer": "Mr. Lee"},
        "turnHandling": {"greetFirst": False},
        "maxDurationSeconds": 600,
        "sttOptions": {"keywords": ["Lee"]},
        "runMode": "s2s",
    }


@respx.mock
def test_voice_dial_turn_handling_audio_options_wire_shape(speko):
    route = respx.post(f"{BASE}/v1/sessions/phone").respond(json=cell.PHONE_SESSION)
    speko.voice.dial(
        {
            "to": "+12015551234",
            "agent_id": "ag_1",
            "turn_handling": {
                "vad": {"provider": "ai-coustics"},
                "noise_cancellation": {"enabled": True, "model": "quail-voice-focus"},
            },
        }
    )
    sent = json.loads(route.calls.last.request.content)
    assert sent["turnHandling"] == {
        "vad": {"provider": "ai-coustics"},
        "noiseCancellation": {"enabled": True, "model": "quail-voice-focus"},
    }

    speko.voice.dial(
        {
            "to": "+12015551234",
            "agent_id": "ag_1",
            "turn_handling": {"noise_cancellation": {"enabled": False}},
        }
    )
    sent = json.loads(route.calls.last.request.content)
    assert sent["turnHandling"] == {"noiseCancellation": {"enabled": False}}


@respx.mock
def test_voices_and_sessions_transcript(speko):
    respx.get(f"{BASE}/v1/voices").respond(
        json={
            "voices": [{"vendor": "cartesia", "id": "v1", "name": "Sophia"}],
            "providers": [
                {
                    "key": "cartesia",
                    "name": "Cartesia",
                    "models": ["sonic-3.5"],
                    "voicesFetchedLive": False,
                }
            ],
        }
    )
    catalog = speko.voices.list(provider="cartesia")
    assert catalog.voices[0].vendor == "cartesia"
    assert catalog.voices[0].models is None


@respx.mock
def test_voices_carry_paxa_models(speko):
    respx.get(f"{BASE}/v1/voices").respond(
        json={
            "voices": [
                {
                    "vendor": "paxa",
                    "id": "namprik",
                    "name": "Nam Prik",
                    "models": ["paxa-tts-flash-v2"],
                }
            ],
            "providers": [],
        }
    )
    catalog = speko.voices.list(provider="paxa")
    assert catalog.voices[0].models == ["paxa-tts-flash-v2"]

    respx.get(f"{BASE}/v1/sessions/sess_1/transcript").respond(
        json={
            "entries": [
                {
                    "id": "t_1",
                    "index": 0,
                    "source": "agent",
                    "text": "Hello!",
                    "startedAt": "2026-07-01T00:00:00.000Z",
                    "endedAt": None,
                    "provider": "openai",
                    "model": "gpt-4o",
                    "eouMs": 120,
                    "llmTtftMs": 300,
                    "ttsTtfbMs": 80,
                    "latencyStatus": "complete",
                    "conversationalLatencyMs": 500,
                    "toolCalls": [{"name": "end_call", "args": "{}"}],
                },
                {
                    "id": "t_2",
                    "index": 1,
                    "source": "user",
                    "text": "Is Friday fine? Friday is fine.",
                    "startedAt": "2026-07-01T00:00:02.000Z",
                    "toolCalls": [],
                    "speaker": "S1",
                    "speakerSegments": [
                        {"speaker": "S1", "text": "Is Friday fine?"},
                        {"speaker": "S2", "text": "Friday is fine."},
                    ],
                },
            ]
        }
    )
    transcript = speko.sessions.transcript("sess_1")
    assert transcript.entries[0].tool_calls[0].name == "end_call"
    assert transcript.entries[0].speaker is None
    assert transcript.entries[0].speaker_segments == []
    assert transcript.entries[1].speaker == "S1"
    assert [s.speaker for s in transcript.entries[1].speaker_segments] == ["S1", "S2"]
    assert transcript.entries[0].conversational_latency_ms == 500


@respx.mock
def test_usage_summary_parses_the_server_shape(speko):
    respx.get(f"{BASE}/v1/usage").respond(json=cell.USAGE)
    usage = speko.usage.get()
    assert usage.balance_usd == 48.75
    assert usage.breakdown[0].key_source == "MANAGED"


@respx.mock
def test_usage_summary_preserves_minutes_and_add_on_costs(speko):
    payload = {
        **cell.USAGE,
        "minutesCost": 1.0,
        "minutesBilledSeconds": 750,
        "addOnCost": 0.25,
        "breakdown": [{**cell.USAGE["breakdown"][0], "chargeKind": "add_on"}],
    }
    respx.get(f"{BASE}/v1/usage").respond(json=payload)
    usage = speko.usage.get()
    assert (usage.minutes_cost, usage.minutes_billed_seconds, usage.add_on_cost) == (
        1.0,
        750,
        0.25,
    )
    assert usage.breakdown[0].charge_kind == "add_on"


@respx.mock
def test_error_mapping(speko):
    respx.get(f"{BASE}/v1/usage").respond(
        status_code=401, json={"error": "bad key", "code": "AUTH_ERROR"}
    )
    with pytest.raises(SpekoAuthError):
        speko.usage.get()

    respx.get(f"{BASE}/v1/credits/balance").respond(
        status_code=429,
        json={"error": "slow down", "code": "RATE_LIMITED"},
        headers={"Retry-After": "7"},
    )
    with pytest.raises(SpekoRateLimitError) as exc:
        speko.credits.get_balance()
    assert exc.value.retry_after == 7


@respx.mock
async def test_async_resources_mirror(aspeko):
    respx.get(f"{BASE}/v1/agents").respond(json=[AGENT_LIST_ITEM])
    agents = await aspeko.agents.list()
    assert agents[0].id == "ag_1"

    route = respx.patch(f"{BASE}/v1/phone-numbers/pn_1").respond(json=PHONE_NUMBER)
    await aspeko.phone_numbers.update("pn_1", {"agent_id": None})
    assert json.loads(route.calls.last.request.content) == {"agentId": None}

    respx.get(f"{BASE}/v1/callbacks").respond(json={"callbacks": []})
    assert await aspeko.callbacks.list(limit=1) == []


@respx.mock
def test_kyb_flow(speko):
    respx.get(f"{BASE}/v1/phone-numbers/kyb").respond(json=cell.KYB_OVERVIEW)
    overview = speko.phone_numbers.get_kyb()
    assert overview.status == "missing"
    assert overview.submission_mode == "manual"
    assert overview.required_attestation.terms_version == "2026-08-22"

    submission = {
        "id": "kyb_1",
        "organizationId": "org_1",
        "status": "submitted",
        "businessProfile": None,
        "authorizedRepresentative": None,
        "attestationAccepted": True,
        "attestedAt": None,
        "submittedByUserId": None,
        "submittedByEmail": None,
        "submittedByApiKeyId": None,
        "submittedAt": "2026-07-01T00:00:00.000Z",
        "reviewerUserId": None,
        "reviewerEmail": None,
        "reviewedAt": None,
        "rejectionReason": None,
        "slackNotificationStatus": "queued",
        "slackNotificationJobId": None,
        "slackNotificationError": None,
        "createdAt": "2026-07-01T00:00:00.000Z",
        "updatedAt": "2026-07-01T00:00:00.000Z",
    }
    route = respx.post(f"{BASE}/v1/phone-numbers/kyb/submit").respond(json=submission)
    business = {
        "legal_name": "Acme Inc",
        "display_name": "Acme",
        "entity_type": "llc",
        "country": "US",
        "website": "https://acme.test",
        "address": {
            "street": "1 Main St",
            "city": "SF",
            "state": "CA",
            "postal_code": "94105",
            "country": "US",
        },
        "use_case": "support",
        "expected_usage": "low",
    }
    rep = {"name": "Jo", "title": "CEO", "email": "jo@acme.test"}
    result = speko.phone_numbers.submit_kyb(
        {
            "business_profile": business,
            "authorized_representative": rep,
            "attestation_accepted": True,
            "attestation_version": cell.KYB_OVERVIEW["requiredAttestation"]["version"],
        }
    )
    assert result.status == "submitted"
    sent = json.loads(route.calls.last.request.content)
    assert sent["attestationAccepted"] is True
    assert sent["attestationVersion"] == "phone-communications-v2"
    assert sent["businessProfile"]["legalName"] == "Acme Inc"

    speko.phone_numbers.submit_kyb(
        {
            "declaration": {
                "business_name": "Acme Inc",
                "use_case": "Inbound support and opted-in reminders",
            },
            "attestation_accepted": True,
            "attestation_version": cell.KYB_OVERVIEW["requiredAttestation"]["version"],
        }
    )
    minimal_sent = json.loads(route.calls.last.request.content)
    assert minimal_sent == {
        "declaration": {
            "businessName": "Acme Inc",
            "useCase": "Inbound support and opted-in reminders",
        },
        "attestationAccepted": True,
        "attestationVersion": "phone-communications-v2",
    }
    assert sent["businessProfile"]["address"]["postalCode"] == "94105"


def test_httpx_client_has_user_agent(speko):
    assert speko._client.headers["User-Agent"].startswith("spekoai-python/")
    assert isinstance(speko._client, httpx.Client)


def test_agent_call_behaviour_settings_serialize_on_the_wire() -> None:
    from spekoai._http import dump_params
    from spekoai.models import AgentUpdateParams, TurnHandling

    assert dump_params({"max_duration_seconds": 900}, AgentUpdateParams) == {
        "maxDurationSeconds": 900
    }
    assert dump_params({"max_duration_seconds": None}, AgentUpdateParams) == {
        "maxDurationSeconds": None
    }
    assert dump_params(
        {"keypad_allowed_keys": ["1", "#"], "machine_budget_seconds": 45}, TurnHandling
    ) == {"keypadAllowedKeys": ["1", "#"], "machineBudgetSeconds": 45}

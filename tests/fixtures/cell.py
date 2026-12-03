"""Wire fixtures for the cell API.

Each object follows the Effect Schema named in CELL_SCHEMA_KEYS, read at
SpekoAI/platform-next commit 241c1940. CELL_SCHEMA_KEYS copies each schema's
field list (with its source file and line) from that commit; tests/test_wire.py
checks every fixture has exactly those keys and that the SDK models parse it.
The TypeScript SDK's test/fixtures/cell.ts holds the same objects.
"""

CELL_SOURCE_COMMIT = "241c1940f2cdb3735348ee07f4ff028c819b84f0"

CELL_SCHEMA_KEYS = {
    "Leg": {
        "source": "platform-next@241c1940 apps/server/src/http/telephony.ts:18",
        "keys": [
            "id",
            "direction",
            "role",
            "status",
            "to",
            "from",
            "transport",
            "capabilityRevision",
            "answeredAt",
            "endedAt",
            "endReason",
            "billableSeconds",
            "chargeMicroUsd"
        ]
    },
    "Call": {
        "source": "platform-next@241c1940 apps/server/src/http/telephony.ts:20",
        "keys": [
            "id",
            "sessionId",
            "direction",
            "agentId",
            "status",
            "createdAt",
            "endedAt",
            "legs"
        ]
    },
    "Transfer": {
        "source": "platform-next@241c1940 apps/server/src/http/telephony.ts:23",
        "keys": [
            "id",
            "callId",
            "mode",
            "to",
            "status",
            "answeredAt",
            "bridgedAt",
            "endedAt",
            "endReason",
            "createdAt",
            "metadata",
            "nextTransferId",
            "fallback"
        ]
    },
    "PhoneSession": {
        "source": "platform-next@241c1940 apps/server/src/http/telephony.ts:28",
        "keys": [
            "sessionId",
            "callId",
            "roomName",
            "status",
            "to",
            "from"
        ]
    },
    "CallEvent": {
        "source": "platform-next@241c1940 apps/server/src/http/telephony.ts:29",
        "keys": [
            "legId",
            "source",
            "type",
            "occurredAt",
            "applied"
        ]
    },
    "CallbackWire": {
        "source": "platform-next@241c1940 apps/server/src/telephony/callbacks.ts:36",
        "keys": [
            "id",
            "sourceSessionId",
            "createdSessionId",
            "agentId",
            "to",
            "from",
            "scheduledAt",
            "status",
            "reason",
            "instructions",
            "summary",
            "failureCause",
            "attemptedAt",
            "dispatchedAt",
            "cancelledAt",
            "createdAt",
            "updatedAt"
        ]
    },
    "CallReportWire": {
        "source": "platform-next@241c1940 apps/server/src/sessions/call-report.ts:9",
        "keys": [
            "call_id",
            "session_id",
            "summary",
            "outcome",
            "outcome_label",
            "analysis_status",
            "structured_data",
            "custom_data",
            "criteria_results",
            "transcript",
            "created_at"
        ]
    },
    "CallReportPendingWire": {
        "source": "platform-next@241c1940 apps/server/src/sessions/call-report.ts:11",
        "keys": [
            "session_id",
            "status",
            "available_at"
        ]
    },
    "SessionEndWire": {
        "source": "platform-next@241c1940 apps/server/src/sessions/end-contracts.ts:3",
        "keys": [
            "ok",
            "status",
            "ended_at"
        ]
    },
    "SetupStatus": {
        "source": "platform-next@241c1940 apps/server/src/telephony/numbers.ts:43",
        "keys": [
            "status",
            "inboundReady",
            "outboundReady",
            "agentReady",
            "issues"
        ]
    },
    "PhoneNumberWire": {
        "source": "platform-next@241c1940 apps/server/src/telephony/numbers.ts:44",
        "keys": [
            "id",
            "organizationId",
            "e164",
            "direction",
            "agentId",
            "routeToBrokerId",
            "label",
            "voicemailGreeting",
            "callerName",
            "callerNamePending",
            "callerNameError",
            "setupStatus",
            "suspendedAt",
            "complianceSuspendedAt",
            "suspensionReason",
            "monthlyPriceMicroUsd",
            "nextChargeAt",
            "releaseAfter",
            "createdAt",
            "updatedAt"
        ]
    },
    "AvailableNumberWire": {
        "source": "platform-next@241c1940 apps/server/src/telephony/numbers.ts:94",
        "keys": [
            "e164",
            "country",
            "locality",
            "region",
            "setupPriceMicroUsd",
            "monthlyPriceMicroUsd",
            "aboveStandardPrice",
            "warm"
        ]
    },
    "NumberOrderWire": {
        "source": "platform-next@241c1940 apps/server/src/telephony/numbers.ts:107",
        "keys": [
            "id",
            "status",
            "e164",
            "setupPriceMicroUsd",
            "monthlyPriceMicroUsd",
            "phoneNumberId",
            "failureReason",
            "createdAt",
            "completedAt"
        ]
    },
    "Attestation": {
        "source": "platform-next@241c1940 apps/server/src/telephony/numbers.ts:125",
        "keys": [
            "version",
            "text",
            "termsVersion"
        ]
    },
    "KybOverview": {
        "source": "platform-next@241c1940 apps/server/src/telephony/numbers.ts:131",
        "keys": [
            "status",
            "submissionMode",
            "submission",
            "declarationPrefill",
            "requiredAttestation",
            "attestationRequired",
            "complianceAccess",
            "complianceHold"
        ]
    },
    "PbxNumberWire": {
        "source": "platform-next@241c1940 apps/server/src/telephony/pbx-trunk.ts:212",
        "keys": [
            "id",
            "e164",
            "agentId",
            "routeToBrokerId",
            "verified",
            "verification"
        ]
    },
    "Usage": {
        "source": "platform-next@241c1940 apps/server/src/domain/contracts.ts:28",
        "keys": [
            "totalSessions",
            "totalMinutes",
            "totalCost",
            "breakdown",
            "balanceUsd",
            "currency"
        ]
    },
    "UsageBreakdown": {
        "source": "platform-next@241c1940 apps/server/src/domain/contracts.ts:30",
        "keys": [
            "provider",
            "metric",
            "keySource",
            "quantity",
            "cost"
        ]
    }
}

CALL_LEG = {
    "id": "leg_1",
    "direction": "outbound",
    "role": "primary",
    "status": "answered",
    "to": "+12015551234",
    "from": "+14155550100",
    "transport": "telnyx-sip-edge",
    "capabilityRevision": "1",
    "answeredAt": "2026-12-03T10:00:00.000Z",
    "endedAt": None,
    "endReason": None,
    "billableSeconds": None,
    "chargeMicroUsd": None
}

CALL = {
    "id": "call_1",
    "sessionId": "6f1c2a9e-1d3b-4c5e-9f70-0a1b2c3d4e5f",
    "direction": "outbound",
    "agentId": "agent_1",
    "status": "active",
    "createdAt": "2026-12-03T10:00:00.000Z",
    "endedAt": None,
    "legs": [
        {
            "id": "leg_1",
            "direction": "outbound",
            "role": "primary",
            "status": "answered",
            "to": "+12015551234",
            "from": "+14155550100",
            "transport": "telnyx-sip-edge",
            "capabilityRevision": "1",
            "answeredAt": "2026-12-03T10:00:00.000Z",
            "endedAt": None,
            "endReason": None,
            "billableSeconds": None,
            "chargeMicroUsd": None
        }
    ]
}

WARM_TRANSFER = {
    "id": "transfer_1",
    "callId": "call_1",
    "mode": "warm",
    "to": "+12015550199",
    "status": "dialing",
    "answeredAt": None,
    "bridgedAt": None,
    "endedAt": None,
    "endReason": None,
    "createdAt": "2026-12-03T10:00:00.000Z",
    "metadata": {
        "ticket": "T-1"
    },
    "nextTransferId": None,
    "fallback": None
}

PHONE_SESSION = {
    "sessionId": "6f1c2a9e-1d3b-4c5e-9f70-0a1b2c3d4e5f",
    "callId": "call_1",
    "roomName": "6f1c2a9e-1d3b-4c5e-9f70-0a1b2c3d4e5f",
    "status": "dialing",
    "to": "+12015551234",
    "from": "+14155550100"
}

CALL_EVENT = {
    "legId": "leg_1",
    "source": "carrier",
    "type": "call.answered",
    "occurredAt": "2026-12-03T10:00:00.000Z",
    "applied": True
}

CALLBACK = {
    "id": "cb_1",
    "sourceSessionId": "6f1c2a9e-1d3b-4c5e-9f70-0a1b2c3d4e5f",
    "createdSessionId": None,
    "agentId": "agent_1",
    "to": "+12015551234",
    "from": "+14155550100",
    "scheduledAt": "2026-12-03T10:00:00.000Z",
    "status": "scheduled",
    "reason": "Asked to be called back",
    "instructions": None,
    "summary": None,
    "failureCause": None,
    "attemptedAt": None,
    "dispatchedAt": None,
    "cancelledAt": None,
    "createdAt": "2026-12-03T10:00:00.000Z",
    "updatedAt": "2026-12-03T10:00:00.000Z"
}

# call-report.ts sets both ids to the session id.
CALL_REPORT = {
    "call_id": "6f1c2a9e-1d3b-4c5e-9f70-0a1b2c3d4e5f",
    "session_id": "6f1c2a9e-1d3b-4c5e-9f70-0a1b2c3d4e5f",
    "summary": "Booked a table for two.",
    "outcome": "completed",
    "outcome_label": None,
    "analysis_status": "completed",
    "structured_data": {
        "custom_data": {}
    },
    "custom_data": {},
    "criteria_results": None,
    "transcript": {
        "entries": []
    },
    "created_at": "2026-12-03T10:00:00.000Z"
}

CALL_REPORT_PENDING = {
    "session_id": "6f1c2a9e-1d3b-4c5e-9f70-0a1b2c3d4e5f",
    "status": "pending",
    "available_at": "2026-12-03T10:00:00.000Z"
}

SESSION_END = {
    "ok": True,
    "status": "ended",
    "ended_at": None
}

PHONE_NUMBER = {
    "id": "pn_1",
    "organizationId": "org_1",
    "e164": "+14155550100",
    "direction": "both",
    "agentId": "agent_1",
    "routeToBrokerId": None,
    "label": "Sales",
    "voicemailGreeting": None,
    "callerName": None,
    "callerNamePending": False,
    "callerNameError": None,
    "setupStatus": {
        "status": "ready",
        "inboundReady": True,
        "outboundReady": True,
        "agentReady": True,
        "issues": []
    },
    "suspendedAt": None,
    "complianceSuspendedAt": None,
    "suspensionReason": None,
    "monthlyPriceMicroUsd": "2000000",
    "nextChargeAt": None,
    "releaseAfter": None,
    "createdAt": "2026-12-03T10:00:00.000Z",
    "updatedAt": "2026-12-03T10:00:00.000Z"
}

AVAILABLE_NUMBER = {
    "e164": "+14155550123",
    "country": "US",
    "locality": "San Francisco",
    "region": "CA",
    "setupPriceMicroUsd": "1000000",
    "monthlyPriceMicroUsd": "2000000",
    "aboveStandardPrice": False,
    "warm": True
}

PENDING_ORDER = {
    "id": "order_1",
    "status": "pending",
    "e164": "+14155550123",
    "setupPriceMicroUsd": "1000000",
    "monthlyPriceMicroUsd": "2000000",
    "phoneNumberId": None,
    "failureReason": None,
    "createdAt": "2026-12-03T10:00:00.000Z",
    "completedAt": None
}

COMPLETED_ORDER = {
    "id": "order_1",
    "status": "completed",
    "e164": "+14155550123",
    "setupPriceMicroUsd": "1000000",
    "monthlyPriceMicroUsd": "2000000",
    "phoneNumberId": "pn_2",
    "failureReason": None,
    "createdAt": "2026-12-03T10:00:00.000Z",
    "completedAt": "2026-12-03T10:00:00.000Z"
}

KYB_OVERVIEW = {
    "status": "missing",
    "submissionMode": "manual",
    "submission": None,
    "declarationPrefill": {
        "businessName": "Acme",
        "useCase": "Customer support calls"
    },
    # PHONE_NUMBER_KYB_ATTESTATION, platform-next@241c1940
    # apps/server/src/identity/auth/phone-grant.ts:4-8 (text shortened).
    "requiredAttestation": {
        "version": "phone-communications-v2",
        "text": "I am authorized to bind the business named above, ...",
        "termsVersion": "2026-08-22"
    },
    "attestationRequired": True,
    "complianceAccess": "awaiting_attestation",
    "complianceHold": None
}

PBX_NUMBER = {
    "id": "pbx_1",
    "e164": "+442071234567",
    "agentId": "agent_1",
    "routeToBrokerId": None,
    "verified": False,
    "verification": {
        "expiresAt": "2026-12-03T10:00:00.000Z",
        "attemptsLeft": 3
    }
}

USAGE = {
    "totalSessions": 3,
    "totalMinutes": 12.5,
    "totalCost": 1.25,
    "breakdown": [
        {
            "provider": "deepgram",
            "metric": "stt_seconds",
            "keySource": "MANAGED",
            "quantity": 750,
            "cost": 0.25
        }
    ],
    "balanceUsd": 48.75,
    "currency": "USD"
}

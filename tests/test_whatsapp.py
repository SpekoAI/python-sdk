import json

import respx

from spekoai import (
    VoiceDialParams,
    WhatsAppConnectParams,
    WhatsAppNumberConnectionCustomerApp,
    WhatsAppNumberConnectionPlatform,
    WhatsAppNumberUpdateParams,
)
from tests.conftest import BASE

WHATSAPP_NUMBER_CUSTOMER_APP = {
    "id": "wa_num_1",
    "phoneNumberId": "123456789012345",
    "e164": "+12015551234",
    "displayName": "Acme Support",
    "agentId": "ag_1",
    "callingStatus": "enabled",
    "callingStatusCheckedAt": "2026-11-17T12:00:00.000Z",
    "connection": {
        "id": "conn_1",
        "kind": "customer_app",
        "webhookUrl": "https://api.speko.dev/webhooks/wa/conn_1",
        "verifyToken": "vt_secret",
    },
    "createdAt": "2026-11-17T12:00:00.000Z",
}

WHATSAPP_NUMBER_PLATFORM = {
    "id": "wa_num_2",
    "phoneNumberId": "999888777666",
    "e164": "+12015559999",
    "displayName": None,
    "agentId": None,
    "callingStatus": "unknown",
    "callingStatusCheckedAt": None,
    "connection": {
        "id": "conn_2",
        "kind": "platform",
    },
    "createdAt": "2026-11-17T12:00:00.000Z",
}


@respx.mock
def test_whatsapp_connect_list_update_disconnect(speko):
    connect_route = respx.post(f"{BASE}/v1/whatsapp/connections").respond(
        201,
        json={
            "id": "conn_1",
            "webhookUrl": "https://api.speko.dev/webhooks/wa/conn_1",
            "verifyToken": "vt_secret",
            "number": {**WHATSAPP_NUMBER_CUSTOMER_APP, "agentId": None},
        },
    )
    list_route = respx.get(f"{BASE}/v1/whatsapp/numbers").respond(
        json={"data": [WHATSAPP_NUMBER_CUSTOMER_APP, WHATSAPP_NUMBER_PLATFORM]}
    )
    patch_route = respx.patch(f"{BASE}/v1/whatsapp/numbers/wa_num%2F1").respond(
        json=WHATSAPP_NUMBER_CUSTOMER_APP
    )
    delete_route = respx.delete(f"{BASE}/v1/whatsapp/connections/conn%2F1").respond(
        json={
            "id": "conn_1",
            "revokedAt": "2026-11-17T12:00:00.000Z",
            "callsNotEnded": 0,
        }
    )

    connection = speko.whatsapp.connect(
        {
            "access_token": "EAAG-token",
            "app_secret": "app-secret",
            "phone_number_id": "123456789012345",
            "agent_id": None,
        }
    )
    assert connection.id == "conn_1"
    assert connection.webhook_url == "https://api.speko.dev/webhooks/wa/conn_1"
    assert connection.number.agent_id is None
    assert json.loads(connect_route.calls.last.request.content) == {
        "accessToken": "EAAG-token",
        "appSecret": "app-secret",
        "phoneNumberId": "123456789012345",
        "agentId": None,
    }

    numbers = speko.whatsapp.list_numbers()
    assert list_route.called
    assert len(numbers) == 2
    assert isinstance(numbers[0].connection, WhatsAppNumberConnectionCustomerApp)
    assert numbers[0].connection.verify_token == "vt_secret"
    assert isinstance(numbers[1].connection, WhatsAppNumberConnectionPlatform)
    assert numbers[1].calling_status == "unknown"

    updated = speko.whatsapp.update_number("wa_num/1", {"agent_id": "ag_1"})
    assert updated.agent_id == "ag_1"
    assert json.loads(patch_route.calls.last.request.content) == {"agentId": "ag_1"}

    speko.whatsapp.update_number("wa_num/1", WhatsAppNumberUpdateParams(agent_id=None))
    assert json.loads(patch_route.calls.last.request.content) == {"agentId": None}

    disconnected = speko.whatsapp.disconnect("conn/1")
    assert delete_route.called
    assert disconnected.id == "conn_1"
    assert disconnected.calls_not_ended == 0


@respx.mock
async def test_async_whatsapp_resource(aspeko):
    connect_route = respx.post(f"{BASE}/v1/whatsapp/connections").respond(
        201,
        json={
            "id": "conn_1",
            "webhookUrl": "https://api.speko.dev/webhooks/wa/conn_1",
            "verifyToken": "vt_secret",
            "number": WHATSAPP_NUMBER_CUSTOMER_APP,
        },
    )
    respx.get(f"{BASE}/v1/whatsapp/numbers").respond(json={"data": []})
    patch_route = respx.patch(f"{BASE}/v1/whatsapp/numbers/wa_num_1").respond(
        json={**WHATSAPP_NUMBER_CUSTOMER_APP, "agentId": None}
    )
    respx.delete(f"{BASE}/v1/whatsapp/connections/conn_1").respond(
        json={
            "id": "conn_1",
            "revokedAt": "2026-11-17T12:00:00.000Z",
            "callsNotEnded": None,
        }
    )

    conn = await aspeko.whatsapp.connect(
        WhatsAppConnectParams(
            access_token="EAAG-token",
            app_secret="app-secret",
            phone_number_id="123456789012345",
            agent_id="ag_1",
        )
    )
    assert conn.number.phone_number_id == "123456789012345"
    assert json.loads(connect_route.calls.last.request.content) == {
        "accessToken": "EAAG-token",
        "appSecret": "app-secret",
        "phoneNumberId": "123456789012345",
        "agentId": "ag_1",
    }

    assert await aspeko.whatsapp.list_numbers() == []

    unlinked = await aspeko.whatsapp.update_number("wa_num_1", {"agent_id": None})
    assert unlinked.agent_id is None
    assert json.loads(patch_route.calls.last.request.content) == {"agentId": None}

    disconnected = await aspeko.whatsapp.disconnect("conn_1")
    assert disconnected.calls_not_ended is None


@respx.mock
def test_voice_dial_supports_whatsapp_channel(speko):
    route = respx.post(f"{BASE}/v1/sessions/phone").respond(
        json={
            "sessionId": "sess_wa_1",
            "callControlId": "cc_1",
            "roomName": "room_1",
            "status": "dialing",
            "to": "+12015551234",
            "from": "+12015550000",
        }
    )
    result = speko.voice.dial(
        VoiceDialParams(
            to="+12015551234",
            from_="+12015550000",
            channel="whatsapp",
            agent_id="ag_1",
        )
    )
    assert result.session_id == "sess_wa_1"
    assert json.loads(route.calls.last.request.content) == {
        "to": "+12015551234",
        "from": "+12015550000",
        "channel": "whatsapp",
        "agentId": "ag_1",
    }

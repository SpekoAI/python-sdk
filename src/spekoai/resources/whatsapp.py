"""WhatsApp numbers connected through your own Meta app."""

from __future__ import annotations

from typing import Any, Union

import httpx

from spekoai._http import dump_params, path_id, raise_for_status
from spekoai.models import (
    WhatsAppConnection,
    WhatsAppConnectParams,
    WhatsAppDisconnectResult,
    WhatsAppNumber,
    WhatsAppNumberUpdateParams,
)

ConnectInput = Union[WhatsAppConnectParams, dict[str, Any]]
NumberUpdateInput = Union[WhatsAppNumberUpdateParams, dict[str, Any]]


class WhatsAppResource:
    """Manage WhatsApp numbers connected through your own Meta app."""

    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def connect(self, params: ConnectInput) -> WhatsAppConnection:
        """Connect a WhatsApp Business number from your Meta app.

        Retrying with the same phone number ID, token, and app secret is safe:
        it returns the existing connection.
        """
        resp = self._client.post(
            "/v1/whatsapp/connections",
            json=dump_params(params, WhatsAppConnectParams),
        )
        raise_for_status(resp)
        return WhatsAppConnection.model_validate(resp.json())

    def list_numbers(self) -> list[WhatsAppNumber]:
        """List the workspace's WhatsApp numbers and their webhook/calling status."""
        resp = self._client.get("/v1/whatsapp/numbers")
        raise_for_status(resp)
        return [WhatsAppNumber.model_validate(row) for row in resp.json().get("data", [])]

    def update_number(self, number_id: str, params: NumberUpdateInput) -> WhatsAppNumber:
        """Set the agent that answers a number, or ``None`` to stop answering."""
        resp = self._client.patch(
            f"/v1/whatsapp/numbers/{path_id(number_id)}",
            json=dump_params(params, WhatsAppNumberUpdateParams),
        )
        raise_for_status(resp)
        return WhatsAppNumber.model_validate(resp.json())

    def disconnect(self, connection_id: str) -> WhatsAppDisconnectResult:
        """Delete the stored token and app secret and remove the number."""
        resp = self._client.delete(f"/v1/whatsapp/connections/{path_id(connection_id)}")
        raise_for_status(resp)
        return WhatsAppDisconnectResult.model_validate(resp.json())


class AsyncWhatsAppResource:
    """Async counterpart to :class:`WhatsAppResource`."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def connect(self, params: ConnectInput) -> WhatsAppConnection:
        """Connect a WhatsApp Business number from your Meta app."""
        resp = await self._client.post(
            "/v1/whatsapp/connections",
            json=dump_params(params, WhatsAppConnectParams),
        )
        raise_for_status(resp)
        return WhatsAppConnection.model_validate(resp.json())

    async def list_numbers(self) -> list[WhatsAppNumber]:
        """List the workspace's WhatsApp numbers and their webhook/calling status."""
        resp = await self._client.get("/v1/whatsapp/numbers")
        raise_for_status(resp)
        return [WhatsAppNumber.model_validate(row) for row in resp.json().get("data", [])]

    async def update_number(self, number_id: str, params: NumberUpdateInput) -> WhatsAppNumber:
        """Set the agent that answers a number, or ``None`` to stop answering."""
        resp = await self._client.patch(
            f"/v1/whatsapp/numbers/{path_id(number_id)}",
            json=dump_params(params, WhatsAppNumberUpdateParams),
        )
        raise_for_status(resp)
        return WhatsAppNumber.model_validate(resp.json())

    async def disconnect(self, connection_id: str) -> WhatsAppDisconnectResult:
        """Delete the stored token and app secret and remove the number."""
        resp = await self._client.delete(f"/v1/whatsapp/connections/{path_id(connection_id)}")
        raise_for_status(resp)
        return WhatsAppDisconnectResult.model_validate(resp.json())

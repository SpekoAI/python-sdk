"""Phone numbers: search and buy managed numbers, import numbers your own
PBX carries, and route each to an agent. Prices are micro-USD strings."""

from __future__ import annotations

from typing import Any, Optional, Union

import httpx

from spekoai._http import dump_params, path_id, query_string, raise_for_status
from spekoai.models import (
    AvailablePhoneNumber,
    PbxNumber,
    PhoneNumberCreateParams,
    PhoneNumberImportParams,
    PhoneNumberKybDraftParams,
    PhoneNumberKybMinimalSubmitParams,
    PhoneNumberKybOverview,
    PhoneNumberKybSubmission,
    PhoneNumberKybSubmitParams,
    PhoneNumberOrder,
    PhoneNumberRow,
    PhoneNumberUpdateParams,
)

CreateInput = Union[PhoneNumberCreateParams, dict[str, Any]]
ImportInput = Union[PhoneNumberImportParams, dict[str, Any]]
UpdateInput = Union[PhoneNumberUpdateParams, dict[str, Any]]
KybDraftInput = Union[PhoneNumberKybDraftParams, dict[str, Any]]
KybSubmitInput = Union[
    PhoneNumberKybMinimalSubmitParams, PhoneNumberKybSubmitParams, dict[str, Any]
]


def _dump_kyb_submit(params: KybSubmitInput) -> dict[str, Any]:
    if isinstance(params, (PhoneNumberKybMinimalSubmitParams, PhoneNumberKybSubmitParams)):
        return params.model_dump(by_alias=True, exclude_unset=True)
    model_cls = (
        PhoneNumberKybMinimalSubmitParams
        if "declaration" in params
        else PhoneNumberKybSubmitParams
    )
    return model_cls.model_validate(params).model_dump(by_alias=True, exclude_unset=True)


def _idempotency(key: Optional[str]) -> dict[str, str]:
    return {"Idempotency-Key": key} if key else {}


class PhoneNumbersResource:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def list(self) -> list[PhoneNumberRow]:
        resp = self._client.get("/v1/phone-numbers")
        raise_for_status(resp)
        return [PhoneNumberRow.model_validate(row) for row in resp.json()]

    def search_available(
        self,
        *,
        country: Optional[str] = None,
        area_code: Optional[str] = None,
        locality: Optional[str] = None,
        state: Optional[str] = None,
        contains: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> list[AvailablePhoneNumber]:
        """Search numbers you can buy. Filter by ISO country (default US),
        area code (2 to 5 digits), state or province, locality, digits the
        number contains, and limit (1 to 50). Each result carries
        setup_price_micro_usd and monthly_price_micro_usd: pass both to create.
        """
        resp = self._client.get(
            "/v1/phone-numbers/available",
            params=query_string(
                {
                    "country": country,
                    "areaCode": area_code,
                    "locality": locality,
                    "state": state,
                    "contains": contains,
                    "limit": limit,
                }
            ),
        )
        raise_for_status(resp)
        return [AvailablePhoneNumber.model_validate(row) for row in resp.json()]

    def get(self, phone_number_id: str) -> PhoneNumberRow:
        resp = self._client.get(f"/v1/phone-numbers/{path_id(phone_number_id)}")
        raise_for_status(resp)
        return PhoneNumberRow.model_validate(resp.json())

    def create(
        self, params: CreateInput, *, idempotency_key: Optional[str] = None
    ) -> PhoneNumberOrder:
        """Buy a number. Returns an order: "completed" (HTTP 201), "pending"
        (202, follow it with get_order) or "failed" (200; also a replay of the
        same idempotency_key).

        Pass expected_setup_price_micro_usd and expected_monthly_price_micro_usd
        from search_available: a price above them is refused with 409 before any
        order exists (a lower price goes through). Pass an idempotency_key minted
        once per intended order and saved with the order body, so a retry of the
        same body cannot buy twice.
        """
        resp = self._client.post(
            "/v1/phone-numbers",
            json=dump_params(params, PhoneNumberCreateParams),
            headers=_idempotency(idempotency_key),
        )
        raise_for_status(resp)
        return PhoneNumberOrder.model_validate(resp.json())

    def get_order(self, order_id: str) -> PhoneNumberOrder:
        """One number order, to follow a pending purchase."""
        resp = self._client.get(f"/v1/phone-numbers/orders/{path_id(order_id)}")
        raise_for_status(resp)
        return PhoneNumberOrder.model_validate(resp.json())

    def list_orders(self) -> list[PhoneNumberOrder]:
        resp = self._client.get("/v1/phone-numbers/orders")
        raise_for_status(resp)
        return [PhoneNumberOrder.model_validate(row) for row in resp.json()]

    def import_number(self, params: ImportInput) -> PbxNumber:
        """Import a number your own PBX or SIP trunk carries, routed to an agent."""
        resp = self._client.post(
            "/v1/phone-numbers/import", json=dump_params(params, PhoneNumberImportParams)
        )
        raise_for_status(resp)
        return PbxNumber.model_validate(resp.json())

    def update(self, phone_number_id: str, params: UpdateInput) -> PhoneNumberRow:
        """Update a number. Pass ``{"agent_id": None}`` explicitly to unlink
        the agent, a string to relink."""
        resp = self._client.patch(
            f"/v1/phone-numbers/{path_id(phone_number_id)}",
            json=dump_params(params, PhoneNumberUpdateParams),
        )
        raise_for_status(resp)
        return PhoneNumberRow.model_validate(resp.json())

    def delete(self, phone_number_id: str) -> bool:
        resp = self._client.delete(f"/v1/phone-numbers/{path_id(phone_number_id)}")
        raise_for_status(resp)
        return bool(resp.json().get("released", False))

    def get_kyb(self) -> PhoneNumberKybOverview:
        """Read business verification state used to gate managed phone-number
        purchases, with the latest submission."""
        resp = self._client.get("/v1/phone-numbers/kyb")
        raise_for_status(resp)
        return PhoneNumberKybOverview.model_validate(resp.json())

    def save_kyb_draft(self, params: KybDraftInput) -> PhoneNumberKybSubmission:
        """Save a draft business verification submission without sending it
        for review."""
        resp = self._client.put(
            "/v1/phone-numbers/kyb/draft",
            json=dump_params(params, PhoneNumberKybDraftParams),
        )
        raise_for_status(resp)
        return PhoneNumberKybSubmission.model_validate(resp.json())

    def submit_kyb(self, params: KybSubmitInput) -> PhoneNumberKybSubmission:
        """Submit business verification for review. ``attestation_accepted``
        must be ``True``."""
        resp = self._client.post(
            "/v1/phone-numbers/kyb/submit",
            json=_dump_kyb_submit(params),
        )
        raise_for_status(resp)
        return PhoneNumberKybSubmission.model_validate(resp.json())


class AsyncPhoneNumbersResource:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def list(self) -> list[PhoneNumberRow]:
        resp = await self._client.get("/v1/phone-numbers")
        raise_for_status(resp)
        return [PhoneNumberRow.model_validate(row) for row in resp.json()]

    async def search_available(
        self,
        *,
        country: Optional[str] = None,
        area_code: Optional[str] = None,
        locality: Optional[str] = None,
        state: Optional[str] = None,
        contains: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> list[AvailablePhoneNumber]:
        resp = await self._client.get(
            "/v1/phone-numbers/available",
            params=query_string(
                {
                    "country": country,
                    "areaCode": area_code,
                    "locality": locality,
                    "state": state,
                    "contains": contains,
                    "limit": limit,
                }
            ),
        )
        raise_for_status(resp)
        return [AvailablePhoneNumber.model_validate(row) for row in resp.json()]

    async def get(self, phone_number_id: str) -> PhoneNumberRow:
        resp = await self._client.get(f"/v1/phone-numbers/{path_id(phone_number_id)}")
        raise_for_status(resp)
        return PhoneNumberRow.model_validate(resp.json())

    async def create(
        self, params: CreateInput, *, idempotency_key: Optional[str] = None
    ) -> PhoneNumberOrder:
        """See PhoneNumbersResource.create."""
        resp = await self._client.post(
            "/v1/phone-numbers",
            json=dump_params(params, PhoneNumberCreateParams),
            headers=_idempotency(idempotency_key),
        )
        raise_for_status(resp)
        return PhoneNumberOrder.model_validate(resp.json())

    async def get_order(self, order_id: str) -> PhoneNumberOrder:
        resp = await self._client.get(f"/v1/phone-numbers/orders/{path_id(order_id)}")
        raise_for_status(resp)
        return PhoneNumberOrder.model_validate(resp.json())

    async def list_orders(self) -> list[PhoneNumberOrder]:
        resp = await self._client.get("/v1/phone-numbers/orders")
        raise_for_status(resp)
        return [PhoneNumberOrder.model_validate(row) for row in resp.json()]

    async def import_number(self, params: ImportInput) -> PbxNumber:
        resp = await self._client.post(
            "/v1/phone-numbers/import", json=dump_params(params, PhoneNumberImportParams)
        )
        raise_for_status(resp)
        return PbxNumber.model_validate(resp.json())

    async def update(self, phone_number_id: str, params: UpdateInput) -> PhoneNumberRow:
        resp = await self._client.patch(
            f"/v1/phone-numbers/{path_id(phone_number_id)}",
            json=dump_params(params, PhoneNumberUpdateParams),
        )
        raise_for_status(resp)
        return PhoneNumberRow.model_validate(resp.json())

    async def delete(self, phone_number_id: str) -> bool:
        resp = await self._client.delete(f"/v1/phone-numbers/{path_id(phone_number_id)}")
        raise_for_status(resp)
        return bool(resp.json().get("released", False))

    async def get_kyb(self) -> PhoneNumberKybOverview:
        resp = await self._client.get("/v1/phone-numbers/kyb")
        raise_for_status(resp)
        return PhoneNumberKybOverview.model_validate(resp.json())

    async def save_kyb_draft(self, params: KybDraftInput) -> PhoneNumberKybSubmission:
        resp = await self._client.put(
            "/v1/phone-numbers/kyb/draft",
            json=dump_params(params, PhoneNumberKybDraftParams),
        )
        raise_for_status(resp)
        return PhoneNumberKybSubmission.model_validate(resp.json())

    async def submit_kyb(self, params: KybSubmitInput) -> PhoneNumberKybSubmission:
        resp = await self._client.post(
            "/v1/phone-numbers/kyb/submit",
            json=_dump_kyb_submit(params),
        )
        raise_for_status(resp)
        return PhoneNumberKybSubmission.model_validate(resp.json())

"""Call reads, lifecycle controls (web join / kill switch), and transfers."""

from __future__ import annotations

from typing import Any, Union

import httpx

from spekoai._http import dump_params, path_id, raise_for_status
from spekoai.models import (
    BlindTransferParams,
    Call,
    CallEvent,
    CallListenCredentials,
    CallRecording,
    CallReport,
    CallReportPending,
    CancelWarmTransferParams,
    EndCallResult,
    FinalizeCallReportResult,
    SendCallMessageParams,
    SendCallMessageResult,
    WarmTransfer,
    WarmTransferParams,
    WebJoinParams,
    WebJoinResult,
)

BlindTransferInput = Union[BlindTransferParams, dict[str, Any]]
WarmTransferInput = Union[WarmTransferParams, dict[str, Any]]
CancelWarmInput = Union[CancelWarmTransferParams, dict[str, Any], None]
WebJoinInput = Union[WebJoinParams, dict[str, Any], None]
SendMessageInput = Union[SendCallMessageParams, dict[str, Any]]


def _finalize_result(resp: httpx.Response) -> FinalizeCallReportResult:
    data = resp.json()
    if resp.status_code == 202 or data.get("status") == "pending":
        return CallReportPending.model_validate(data)
    return CallReport.model_validate(data)


class CallsResource:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def get(self, call_id: str) -> Call:
        resp = self._client.get(f"/v1/calls/{path_id(call_id)}")
        raise_for_status(resp)
        return Call.model_validate(resp.json())

    def events(self, call_id: str) -> list[CallEvent]:
        resp = self._client.get(f"/v1/calls/{path_id(call_id)}/events")
        raise_for_status(resp)
        return [CallEvent.model_validate(row) for row in resp.json().get("events", [])]

    def report(self, call_id: str) -> CallReport:
        resp = self._client.get(f"/v1/calls/{path_id(call_id)}/report")
        raise_for_status(resp)
        return CallReport.model_validate(resp.json())

    def finalize_report(self, call_id: str) -> FinalizeCallReportResult:
        """Return the report if it exists, else CallReportPending (HTTP 202)
        with available_at, when the post-call job is due. It does not start
        or hurry that job."""
        resp = self._client.post(f"/v1/calls/{path_id(call_id)}/report/finalize", json={})
        raise_for_status(resp)
        return _finalize_result(resp)

    def recording(self, call_id: str) -> CallRecording:
        resp = self._client.get(f"/v1/calls/{path_id(call_id)}/recording")
        raise_for_status(resp)
        return CallRecording.model_validate(resp.json())

    def web_join(self, call_id: str, params: WebJoinInput = None) -> WebJoinResult:
        """Take a live call over from the browser: mint a short-lived token
        for ``CallTakeover.connect({ url, token })`` from ``@spekoai/client``.
        Once the browser's microphone reaches the call, the caller hears it
        and the agent goes silent; when the browser leaves, the agent takes
        the call back. A 409 ``CALL_NOT_ANSWERED`` means an outbound call is
        still ringing, ``WEB_JOIN_UNSUPPORTED`` that the call has no LiveKit
        room; 429 ``RATE_LIMITED`` allows 10 a minute for a call.

        Mint at click time — the token is short-TTL and a 409 means the call
        is no longer live. Concurrent/repeat joins are allowed.
        """
        body = dump_params(params, WebJoinParams) if params else {}
        resp = self._client.post(f"/v1/calls/{path_id(call_id)}/web-join", json=body)
        raise_for_status(resp)
        return WebJoinResult.model_validate(resp.json())

    def listen(self, call_id: str) -> CallListenCredentials:
        """Mint a credential that lets one browser hear THIS live call
        without taking part in it. Pass ``token`` and ``url`` to
        ``@spekoai/client``'s ``CallListener.connect``.

        The token can only join the call and receive its audio. It cannot
        publish audio or data, the people on the call cannot see the listener,
        and the agent keeps talking (unlike ``web_join``, which mutes it). The
        token is accepted for 60 seconds, so mint one per click and never
        store it. The server removes every listener when the call ends.

        Raises ``SpekoApiError`` with ``code`` ``NOT_FOUND`` (404),
        ``CALL_NOT_LIVE`` (409, the call ended), ``LISTEN_NOT_SUPPORTED``
        (409, this call type has no audio to join), ``LISTENER_LIMIT_REACHED``
        (409, five listeners per call) or ``LISTEN_DISABLED`` (503).
        """
        resp = self._client.post(f"/v1/calls/{path_id(call_id)}/listen", json={})
        raise_for_status(resp)
        return CallListenCredentials.model_validate(resp.json())

    def end(self, session_id: str) -> EndCallResult:
        """End a live call now (kill switch): tears the room down, which
        hangs up every leg. Takes the session id (``VoiceDialResult.session_id``,
        ``Call.session_id``), not the telephony ``call_id``: the cell ends
        sessions and answers 404 for a telephony id. Returns
        ``status='ending'`` once teardown was requested, ``'ended'`` when the
        session had nothing to tear down, or ``'already_ended'`` if the call
        was over."""
        resp = self._client.post(f"/v1/calls/{path_id(session_id)}/end", json={})
        raise_for_status(resp)
        return EndCallResult.model_validate(resp.json())

    def send_message(self, call_id: str, params: SendMessageInput) -> SendCallMessageResult:
        """Push an update from your backend into a live call. In ``respond``
        mode (default) the agent tells the caller at the next gap in the
        conversation; in ``context`` mode it only adds the text to the
        agent's context. In ``instruct`` mode the text steers the agent: it
        follows it for the rest of the call without saying it. A 409 means
        the call is no longer live (``CALL_NOT_LIVE``) or cannot take
        messages (``MESSAGES_UNSUPPORTED``)."""
        resp = self._client.post(
            f"/v1/calls/{path_id(call_id)}/messages",
            json=dump_params(params, SendCallMessageParams),
        )
        raise_for_status(resp)
        return SendCallMessageResult.model_validate(resp.json())

    def blind_transfer(self, call_id: str, params: BlindTransferInput) -> Call:
        resp = self._client.post(
            f"/v1/calls/{path_id(call_id)}/transfers/blind",
            json=dump_params(params, BlindTransferParams),
        )
        raise_for_status(resp)
        return Call.model_validate(resp.json())

    def warm_transfer(self, call_id: str, params: WarmTransferInput) -> WarmTransfer:
        resp = self._client.post(
            f"/v1/calls/{path_id(call_id)}/transfers/warm",
            json=dump_params(params, WarmTransferParams),
        )
        raise_for_status(resp)
        return WarmTransfer.model_validate(resp.json())

    def complete_warm_transfer(
        self, call_id: str, transfer_id: str
    ) -> WarmTransfer:
        body: dict[str, Any] = {}
        resp = self._client.post(
            f"/v1/calls/{path_id(call_id)}/transfers/{path_id(transfer_id)}/complete",
            json=body,
        )
        raise_for_status(resp)
        return WarmTransfer.model_validate(resp.json())

    def cancel_warm_transfer(
        self, call_id: str, transfer_id: str, params: CancelWarmInput = None
    ) -> WarmTransfer:
        body = dump_params(params, CancelWarmTransferParams) if params else {}
        resp = self._client.post(
            f"/v1/calls/{path_id(call_id)}/transfers/{path_id(transfer_id)}/cancel",
            json=body,
        )
        raise_for_status(resp)
        return WarmTransfer.model_validate(resp.json())


class AsyncCallsResource:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def get(self, call_id: str) -> Call:
        resp = await self._client.get(f"/v1/calls/{path_id(call_id)}")
        raise_for_status(resp)
        return Call.model_validate(resp.json())

    async def events(self, call_id: str) -> list[CallEvent]:
        resp = await self._client.get(f"/v1/calls/{path_id(call_id)}/events")
        raise_for_status(resp)
        return [CallEvent.model_validate(row) for row in resp.json().get("events", [])]

    async def report(self, call_id: str) -> CallReport:
        resp = await self._client.get(f"/v1/calls/{path_id(call_id)}/report")
        raise_for_status(resp)
        return CallReport.model_validate(resp.json())

    async def finalize_report(self, call_id: str) -> FinalizeCallReportResult:
        resp = await self._client.post(f"/v1/calls/{path_id(call_id)}/report/finalize", json={})
        raise_for_status(resp)
        return _finalize_result(resp)

    async def recording(self, call_id: str) -> CallRecording:
        resp = await self._client.get(f"/v1/calls/{path_id(call_id)}/recording")
        raise_for_status(resp)
        return CallRecording.model_validate(resp.json())

    async def web_join(self, call_id: str, params: WebJoinInput = None) -> WebJoinResult:
        body = dump_params(params, WebJoinParams) if params else {}
        resp = await self._client.post(f"/v1/calls/{path_id(call_id)}/web-join", json=body)
        raise_for_status(resp)
        return WebJoinResult.model_validate(resp.json())

    async def listen(self, call_id: str) -> CallListenCredentials:
        resp = await self._client.post(f"/v1/calls/{path_id(call_id)}/listen", json={})
        raise_for_status(resp)
        return CallListenCredentials.model_validate(resp.json())

    async def end(self, session_id: str) -> EndCallResult:
        """See CallsResource.end: takes the session id, not the telephony call_id."""
        resp = await self._client.post(f"/v1/calls/{path_id(session_id)}/end", json={})
        raise_for_status(resp)
        return EndCallResult.model_validate(resp.json())

    async def send_message(self, call_id: str, params: SendMessageInput) -> SendCallMessageResult:
        resp = await self._client.post(
            f"/v1/calls/{path_id(call_id)}/messages",
            json=dump_params(params, SendCallMessageParams),
        )
        raise_for_status(resp)
        return SendCallMessageResult.model_validate(resp.json())

    async def blind_transfer(self, call_id: str, params: BlindTransferInput) -> Call:
        resp = await self._client.post(
            f"/v1/calls/{path_id(call_id)}/transfers/blind",
            json=dump_params(params, BlindTransferParams),
        )
        raise_for_status(resp)
        return Call.model_validate(resp.json())

    async def warm_transfer(
        self, call_id: str, params: WarmTransferInput
    ) -> WarmTransfer:
        resp = await self._client.post(
            f"/v1/calls/{path_id(call_id)}/transfers/warm",
            json=dump_params(params, WarmTransferParams),
        )
        raise_for_status(resp)
        return WarmTransfer.model_validate(resp.json())

    async def complete_warm_transfer(
        self, call_id: str, transfer_id: str
    ) -> WarmTransfer:
        body: dict[str, Any] = {}
        resp = await self._client.post(
            f"/v1/calls/{path_id(call_id)}/transfers/{path_id(transfer_id)}/complete",
            json=body,
        )
        raise_for_status(resp)
        return WarmTransfer.model_validate(resp.json())

    async def cancel_warm_transfer(
        self, call_id: str, transfer_id: str, params: CancelWarmInput = None
    ) -> WarmTransfer:
        body = dump_params(params, CancelWarmTransferParams) if params else {}
        resp = await self._client.post(
            f"/v1/calls/{path_id(call_id)}/transfers/{path_id(transfer_id)}/cancel",
            json=body,
        )
        raise_for_status(resp)
        return WarmTransfer.model_validate(resp.json())

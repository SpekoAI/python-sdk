"""Session-scoped reads. A session_id is the id returned by voice.dial(...)
or session create, and Call.session_id."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import AsyncGenerator, Generator
from typing import Any, Optional

import httpx

from spekoai._http import (
    aiter_sse,
    araise_for_status_streamed,
    iter_sse,
    path_id,
    raise_for_status,
    raise_for_status_streamed,
)
from spekoai.errors import SpekoApiError
from spekoai.models import (
    SessionStreamEnd,
    SessionStreamEvent,
    SessionStreamStatus,
    SessionStreamTranscript,
    SessionTranscript,
    SessionTranscriptEntry,
)

_MAX_RECONNECT_ATTEMPTS = 10


class _StreamState:
    def __init__(self, cursor: Optional[str]) -> None:
        match = re.fullmatch(r"(-?[0-9]{1,16}):[0-9]+", (cursor or "").strip())
        self.turn_index = int(match[1]) if match else -1
        if not -1 <= self.turn_index <= 2**53 - 1:
            self.turn_index = -1
        self.status: Optional[tuple[str, Optional[str]]] = None
        self.failures = 0

    @property
    def cursor(self) -> str:
        return f"{self.turn_index}:0"

    def accept(self, event: str, data: Any) -> Optional[SessionStreamEvent]:
        if not isinstance(data, dict):
            return None
        if event == "transcript":
            turn = SessionTranscriptEntry.model_validate(data)
            if turn.index > self.turn_index:
                self.turn_index = turn.index
                self.failures = 0
                return SessionStreamTranscript(turn=turn)
        if event == "status":
            status = SessionStreamStatus.model_validate(data)
            current = (status.status, status.ended_at)
            self.failures = 0
            if current != self.status:
                self.status = current
                return status
        if event == "end" and data.get("reason") == "session_ended":
            return SessionStreamEnd()
        return None

    def reconnect_delay(self) -> float:
        self.failures += 1
        if self.failures >= _MAX_RECONNECT_ATTEMPTS:
            raise SpekoApiError("Session stream repeatedly disconnected", 0, "STREAM_DISCONNECTED")
        return 0.5 * self.failures



class SessionsResource:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def transcript(self, session_id: str) -> SessionTranscript:
        """Transcript snapshot, oldest turn first. Use stream() for live turns."""
        resp = self._client.get(f"/v1/sessions/{path_id(session_id)}/transcript")
        raise_for_status(resp)
        return SessionTranscript.model_validate(resp.json())

    def stream(
        self, session_id: str, *, cursor: Optional[str] = None
    ) -> Generator[SessionStreamEvent, None, None]:
        """Follow live status and transcript turns until the session ends.

        The iterator resumes automatically after the last turn it delivered.
        Pass ``cursor="<lastTurnIndex>:0"`` to resume in a new iterator.
        Close the iterator with ``.close()`` to stop early.
        """
        state = _StreamState(cursor)
        path = f"/v1/sessions/{path_id(session_id)}/stream"
        while True:
            ended = None
            try:
                with self._client.stream(
                    "GET", path, params={"cursor": state.cursor},
                    headers={"Accept": "text/event-stream"},
                ) as resp:
                    raise_for_status_streamed(resp)
                    for event, data in iter_sse(resp.iter_text()):
                        if event == "end" and isinstance(data, dict) and data.get("reason") == "timeout":
                            state.failures = 0
                            break
                        item = state.accept(event, data)
                        if isinstance(item, SessionStreamEnd):
                            ended = item
                            break
                        if item is not None:
                            yield item
            except SpekoApiError as error:
                if 400 <= error.status < 500:
                    raise
            except httpx.TransportError:
                pass
            if ended is not None:
                yield ended
                return
            time.sleep(state.reconnect_delay())


class AsyncSessionsResource:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def transcript(self, session_id: str) -> SessionTranscript:
        """Transcript of a session (async)."""
        resp = await self._client.get(f"/v1/sessions/{path_id(session_id)}/transcript")
        raise_for_status(resp)
        return SessionTranscript.model_validate(resp.json())

    async def stream(
        self, session_id: str, *, cursor: Optional[str] = None
    ) -> AsyncGenerator[SessionStreamEvent, None]:
        """Follow live status and transcript turns until the session ends.

        The iterator resumes automatically after the last turn it delivered.
        Pass ``cursor="<lastTurnIndex>:0"`` to resume in a new iterator.
        Cancellation interrupts an active read. If your task does work between
        turns, close the iterator with ``await stream.aclose()`` in a
        ``finally`` block when stopping early.
        """
        state = _StreamState(cursor)
        path = f"/v1/sessions/{path_id(session_id)}/stream"
        while True:
            ended = None
            try:
                async with self._client.stream(
                    "GET", path, params={"cursor": state.cursor},
                    headers={"Accept": "text/event-stream"},
                ) as resp:
                    await araise_for_status_streamed(resp)
                    async for event, data in aiter_sse(resp.aiter_text()):
                        if event == "end" and isinstance(data, dict) and data.get("reason") == "timeout":
                            state.failures = 0
                            break
                        item = state.accept(event, data)
                        if isinstance(item, SessionStreamEnd):
                            ended = item
                            break
                        if item is not None:
                            yield item
            except SpekoApiError as error:
                if 400 <= error.status < 500:
                    raise
            except httpx.TransportError:
                pass
            if ended is not None:
                yield ended
                return
            await asyncio.sleep(state.reconnect_delay())

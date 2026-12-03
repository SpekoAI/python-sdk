"""Session-scoped reads. A session_id is the id returned by voice.dial(...)
or session create, and Call.session_id."""

from __future__ import annotations

import httpx

from spekoai._http import path_id, raise_for_status
from spekoai.models import SessionTranscript


class SessionsResource:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def transcript(self, session_id: str) -> SessionTranscript:
        """Transcript of a session, oldest turn first. For live events, use
        workspace webhooks; read this when the call ends."""
        resp = self._client.get(f"/v1/sessions/{path_id(session_id)}/transcript")
        raise_for_status(resp)
        return SessionTranscript.model_validate(resp.json())


class AsyncSessionsResource:
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def transcript(self, session_id: str) -> SessionTranscript:
        """Transcript of a session (async)."""
        resp = await self._client.get(f"/v1/sessions/{path_id(session_id)}/transcript")
        raise_for_status(resp)
        return SessionTranscript.model_validate(resp.json())

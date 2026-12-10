import json

import httpx
import pytest

from spekoai import SpekoApiError
from spekoai.resources.sessions import AsyncSessionsResource, SessionsResource


def frame(event, data):
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def turn(index):
    return frame(
        "transcript",
        {
            "id": str(index), "index": index, "source": "user", "text": "Hello\u2028there",
            "startedAt": "2026-12-10T12:00:00Z",
        },
    )


@pytest.fixture
def transport():
    status = frame("status", {"status": "active", "endedAt": None})
    bodies = iter([
        status + turn(4) + turn(5)[:-2],
        status + turn(4) + turn(5) + frame("end", {"reason": "session_ended"}),
    ])
    cursors = []

    def handle(request):
        assert request.url.path == "/v1/sessions/session/stream"
        assert request.headers["accept"] == "text/event-stream"
        cursors.append(request.url.params["cursor"])
        return httpx.Response(
            200, text=next(bodies), headers={"content-type": "text/event-stream"}
        )

    return httpx.MockTransport(handle), cursors


def test_stream_resumes_after_last_complete_turn(transport):
    mock, cursors = transport
    with httpx.Client(base_url="https://api.test", transport=mock) as client:
        events = list(SessionsResource(client).stream("session", cursor="3:0"))
    assert [event.type for event in events] == ["status", "transcript", "transcript", "end"]
    assert [event.turn.index for event in events if event.type == "transcript"] == [4, 5]
    assert cursors == ["3:0", "4:0"]


@pytest.mark.asyncio
async def test_async_stream_resumes_after_last_complete_turn(transport):
    mock, cursors = transport
    async with httpx.AsyncClient(base_url="https://api.test", transport=mock) as client:
        events = [
            event async for event in AsyncSessionsResource(client).stream("session", cursor="3:0")
        ]
    assert [event.type for event in events] == ["status", "transcript", "transcript", "end"]
    assert [event.turn.index for event in events if event.type == "transcript"] == [4, 5]
    assert cursors == ["3:0", "4:0"]


def test_missing_session_raises():
    mock = httpx.MockTransport(
        lambda _: httpx.Response(404, json={"error": "Session not found", "code": "NOT_FOUND"})
    )
    with httpx.Client(base_url="https://api.test", transport=mock) as client:
        with pytest.raises(SpekoApiError) as caught:
            next(SessionsResource(client).stream("missing"))
    assert caught.value.status == 404


class TerminalBody(httpx.SyncByteStream, httpx.AsyncByteStream):
    closed = False

    def __iter__(self):
        yield frame("end", {"reason": "session_ended"}).encode()
        pytest.fail("read again after the end frame")

    async def __aiter__(self):
        yield frame("end", {"reason": "session_ended"}).encode()
        pytest.fail("read again after the end frame")

    def close(self):
        self.closed = True

    async def aclose(self):
        self.close()


def test_end_releases_sync_response_before_delivery():
    body = TerminalBody()
    mock = httpx.MockTransport(lambda _: httpx.Response(200, stream=body))
    with httpx.Client(base_url="https://api.test", transport=mock) as client:
        stream = SessionsResource(client).stream("session")
        try:
            assert next(stream).type == "end"
            assert body.closed
        finally:
            stream.close()


@pytest.mark.asyncio
async def test_end_releases_async_response_before_delivery():
    body = TerminalBody()
    mock = httpx.MockTransport(lambda _: httpx.Response(200, stream=body))
    async with httpx.AsyncClient(base_url="https://api.test", transport=mock) as client:
        stream = AsyncSessionsResource(client).stream("session")
        try:
            assert (await stream.__anext__()).type == "end"
            assert body.closed
        finally:
            await stream.aclose()

"""OpenAI Realtime WebRTC audio track and data-channel transport."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from fractions import Fraction
from typing import Any, Optional, Union

import httpx
from aiortc import AudioStreamTrack, RTCPeerConnection, RTCSessionDescription
from av import AudioFrame, AudioResampler

_CLOSED = object()


class _OpenAIInputAudioTrack(AudioStreamTrack):
    """Paced 24 kHz mono PCM input for OpenAI's WebRTC media path."""

    _sample_rate = 24000
    _samples_per_frame = 480
    _bytes_per_frame = _samples_per_frame * 2

    def __init__(self) -> None:
        super().__init__()
        self._queue: asyncio.Queue[bytes] = asyncio.Queue()
        self._pending = bytearray()
        self._pts = 0
        self._next_frame_at: Optional[float] = None

    async def push(self, pcm: bytes) -> None:
        if self.readyState != "live" or not pcm:
            return
        self._pending.extend(pcm)
        while len(self._pending) >= self._bytes_per_frame:
            frame = bytes(self._pending[: self._bytes_per_frame])
            del self._pending[: self._bytes_per_frame]
            await self._queue.put(frame)

    async def flush(self) -> None:
        if self.readyState != "live" or not self._pending:
            return
        padded = bytes(self._pending).ljust(self._bytes_per_frame, b"\0")
        self._pending.clear()
        await self._queue.put(padded)

    async def recv(self) -> AudioFrame:
        if self.readyState != "live":
            return await super().recv()
        loop = asyncio.get_running_loop()
        now = loop.time()
        if self._next_frame_at is None:
            self._next_frame_at = now
        if self._next_frame_at > now:
            await asyncio.sleep(self._next_frame_at - now)
        self._next_frame_at = max(self._next_frame_at, loop.time()) + (
            self._samples_per_frame / self._sample_rate
        )
        try:
            pcm = self._queue.get_nowait()
        except asyncio.QueueEmpty:
            pcm = bytes(self._bytes_per_frame)
        frame = AudioFrame(format="s16", layout="mono", samples=self._samples_per_frame)
        plane = frame.planes[0]
        plane.update(pcm.ljust(plane.buffer_size, b"\0"))
        frame.pts = self._pts
        frame.sample_rate = self._sample_rate
        frame.time_base = Fraction(1, self._sample_rate)
        self._pts += self._samples_per_frame
        return frame


class _OpenAIWebRTCConnection:
    def __init__(
        self,
        peer: RTCPeerConnection,
        channel: Any,
        input_track: _OpenAIInputAudioTrack,
    ) -> None:
        self._peer = peer
        self._channel = channel
        self._input_track = input_track
        self._incoming: asyncio.Queue[object] = asyncio.Queue()
        self._ready = asyncio.Event()
        self._disconnected = asyncio.Event()
        self.peer_closed_at: Optional[float] = None
        self._closed = False
        self._iteration_finished = False
        self._output_tasks: set[asyncio.Task[Any]] = set()

        @channel.on("open")
        def on_open() -> None:
            self._ready.set()

        @channel.on("message")
        def on_message(message: Any) -> None:
            if isinstance(message, str):
                self._incoming.put_nowait(message)

        @channel.on("close")
        def on_channel_close() -> None:
            self._finish_iteration()

        @peer.on("track")
        def on_track(track: Any) -> None:
            if getattr(track, "kind", "") != "audio":
                return
            task = asyncio.create_task(self._receive_audio(track))
            self._output_tasks.add(task)
            task.add_done_callback(self._output_tasks.discard)

        @peer.on("connectionstatechange")
        def on_connection_state_change() -> None:
            if peer.connectionState in ("failed", "closed"):
                self._finish_iteration()

    async def wait_ready(self) -> None:
        await self._ready.wait()
        if self._disconnected.is_set():
            raise ConnectionError("OpenAI Realtime control channel closed during setup.")

    async def wait_closed(self) -> None:
        await self._disconnected.wait()

    async def send(self, payload: str) -> None:
        if self._closed or self._channel.readyState != "open":
            raise RuntimeError("OpenAI WebRTC data channel is not open")
        self._channel.send(payload)

    async def send_audio(self, pcm: bytes) -> None:
        if not self._closed:
            await self._input_track.push(pcm)
        else:
            raise ConnectionError("OpenAI Realtime is closed.")

    async def commit_audio(self) -> None:
        if not self._closed:
            await self._input_track.flush()

    async def recv(self) -> Union[str, bytes]:
        if self._iteration_finished and self._incoming.empty():
            raise EOFError("OpenAI Realtime connection closed")
        message = await self._incoming.get()
        if message is _CLOSED:
            raise EOFError("OpenAI WebRTC connection closed")
        if not isinstance(message, (str, bytes)):
            raise TypeError("Invalid OpenAI WebRTC message")
        return message

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._finish_iteration()
        self._input_track.stop()
        try:
            self._channel.close()
        except Exception:
            pass
        output_tasks = list(self._output_tasks)
        for task in output_tasks:
            task.cancel()
        if output_tasks:
            await asyncio.gather(*output_tasks, return_exceptions=True)
        await self._peer.close()

    async def _receive_audio(self, track: Any) -> None:
        resampler = AudioResampler(format="s16", layout="mono", rate=24000)
        try:
            while not self._closed:
                source = await track.recv()
                for frame in resampler.resample(source):
                    size = frame.samples * 2
                    await self._incoming.put(bytes(frame.planes[0])[:size])
        except (asyncio.CancelledError, EOFError):
            return
        except Exception:
            self._finish_iteration()

    def _finish_iteration(self) -> None:
        if self._iteration_finished:
            return
        self._iteration_finished = True
        self.peer_closed_at = time.monotonic()
        self._ready.set()
        self._disconnected.set()
        self._incoming.put_nowait(_CLOSED)


async def open_webrtc(endpoint: str, token: str, expires_at: datetime) -> _OpenAIWebRTCConnection:
    peer = RTCPeerConnection()
    track = _OpenAIInputAudioTrack()
    connection: Optional[_OpenAIWebRTCConnection] = None

    async def negotiate() -> _OpenAIWebRTCConnection:
        nonlocal connection
        peer.addTrack(track)
        connection = _OpenAIWebRTCConnection(peer, peer.createDataChannel("oai-events"), track)
        await peer.setLocalDescription(await peer.createOffer())
        description = peer.localDescription
        if not description or not description.sdp:
            raise ConnectionError("OpenAI Realtime offer has no SDP.")
        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
            if datetime.now(timezone.utc) >= expires_at:
                raise ConnectionError("The BYOK realtime plan expired during WebRTC setup.")
            response = await client.post(
                endpoint, content=description.sdp,
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/sdp"},
            )
        if not response.is_success:
            raise ConnectionError(f"OpenAI Realtime setup failed with HTTP {response.status_code}.")
        answer = response.text
        if not answer or len(answer) > 128 * 1024:
            raise ConnectionError("Invalid OpenAI Realtime SDP answer.")
        await peer.setRemoteDescription(RTCSessionDescription(sdp=answer, type="answer"))
        await connection.wait_ready()
        return connection

    try:
        return await asyncio.wait_for(negotiate(), timeout=15)
    except BaseException:
        if connection is not None:
            await connection.close()
        else:
            track.stop()
            await peer.close()
        raise

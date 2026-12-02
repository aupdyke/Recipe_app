"""Thread-safe publish/subscribe bus feeding the WebSocket endpoints.

The playback engine and processing workers run in threads; they call
:meth:`EventBus.publish` which hops onto the asyncio loop. Each WebSocket
client owns a bounded queue – a slow client drops old events instead of
growing memory without bound.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger(__name__)


@dataclass
class Event:
    type: str
    data: dict[str, Any]
    ts: float = field(default_factory=time.time)

    def as_dict(self) -> dict[str, Any]:
        return {"type": self.type, "data": self.data, "ts": self.ts}


class EventBus:
    def __init__(self, queue_size: int = 100) -> None:
        self._subscribers: set[asyncio.Queue[Event]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue_size = queue_size

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self) -> asyncio.Queue[Event]:
        q: asyncio.Queue[Event] = asyncio.Queue(maxsize=self._queue_size)
        self._subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[Event]) -> None:
        self._subscribers.discard(q)

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def _deliver(self, event: Event) -> None:
        for q in list(self._subscribers):
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:  # pragma: no cover
                    pass
            q.put_nowait(event)

    def publish(self, type_: str, data: dict[str, Any] | None = None) -> None:
        """Publish from any thread."""
        event = Event(type_, data or {})
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            self._deliver(event)
        else:
            try:
                loop.call_soon_threadsafe(self._deliver, event)
            except RuntimeError:  # loop shutting down
                pass


class FrameTap:
    """Latest-frame mailbox for the live display mirror (binary WebSocket).

    The renderer calls :meth:`push` for every frame; consumers wait on
    :meth:`wait_next` and only ever see the newest frame, so mirroring never
    slows playback.
    """

    def __init__(self) -> None:
        self._frame: bytes | None = None
        self._seq = 0
        self.listeners = 0

    @property
    def active(self) -> bool:
        return self.listeners > 0

    @property
    def latest(self) -> bytes | None:
        return self._frame

    @property
    def seq(self) -> int:
        return self._seq

    def push(self, frame: bytes | bytearray | memoryview) -> None:
        # bytes() copies: the renderer reuses its buffers between frames.
        self._frame = bytes(frame)
        self._seq += 1

    async def wait_next(self, last_seq: int, interval: float, timeout: float = 5.0) -> tuple[int, bytes | None]:
        """Wait (polling at ``interval``) until a frame newer than ``last_seq`` exists."""
        waited = 0.0
        while self._seq == last_seq and waited < timeout:
            await asyncio.sleep(interval)
            waited += interval
        return self._seq, self._frame

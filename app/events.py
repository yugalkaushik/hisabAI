"""In-process pub/sub for Server-Sent Events (system design section 11).

Routes that are plain `def` run in a worker thread, so publish() hands the event to the
event loop thread-safely. Run uvicorn with one worker so every panel shares this bus.
"""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

QUEUE_SIZE = 100


class EventBus:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    async def subscribe(self) -> AsyncIterator[dict[str, Any]]:
        if self._loop is None:
            self._loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue(maxsize=QUEUE_SIZE)
        self._subscribers.add(queue)
        try:
            while True:
                yield await queue.get()
        finally:
            self._subscribers.discard(queue)

    def _deliver(self, event: dict[str, Any]) -> None:
        for queue in list(self._subscribers):
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                pass  # a stuck panel must not block the others

    def publish(self, type_: str, data: dict[str, Any] | None = None) -> None:
        """Send {type, data} to every open panel. Safe to call from any thread."""
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        event = {"type": type_, "data": data or {}}
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is loop:
            self._deliver(event)
        else:
            loop.call_soon_threadsafe(self._deliver, event)


bus = EventBus()


def publish(type_: str, **data: Any) -> None:
    bus.publish(type_, data)

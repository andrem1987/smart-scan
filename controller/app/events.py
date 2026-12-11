"""Einfacher In-Process-Eventbus für Server-Sent Events."""
from __future__ import annotations

import asyncio
import json
from typing import Any


class EventBus:
    def __init__(self):
        self.loop: asyncio.AbstractEventLoop | None = None
        self.queues: set[asyncio.Queue] = set()

    def attach(self, loop):
        self.loop = loop

    def publish(self, kind: str, data: Any):
        if not self.loop:
            return
        msg = f"event: {kind}\ndata: {json.dumps(data, default=str)}\n\n"

        def _put():
            for q in list(self.queues):
                if q.qsize() < 500:
                    q.put_nowait(msg)
        self.loop.call_soon_threadsafe(_put)

    async def stream(self):
        q: asyncio.Queue = asyncio.Queue()
        self.queues.add(q)
        try:
            yield "retry: 3000\n\n"
            while True:
                try:
                    msg = await asyncio.wait_for(q.get(), timeout=20)
                    yield msg
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            self.queues.discard(q)


bus = EventBus()

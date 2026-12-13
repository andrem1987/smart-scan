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
        # Jobs eines Benutzers nur an ihn selbst und an Admins (Tasten-Scans ohne Benutzer an alle)
        audience = data.get("user_id") if kind in ("job", "integrations") and isinstance(data, dict) else None

        def _put():
            for q in list(self.queues):
                if q.qsize() < 500:
                    q.put_nowait((audience, msg))
        self.loop.call_soon_threadsafe(_put)

    async def stream(self, viewer=None):
        q: asyncio.Queue = asyncio.Queue()
        self.queues.add(q)
        try:
            yield "retry: 3000\n\n"
            while True:
                try:
                    audience, msg = await asyncio.wait_for(q.get(), timeout=20)
                    if audience is not None and viewer is not None and not viewer.can_see_job(audience):
                        continue
                    yield msg
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            self.queues.discard(q)


bus = EventBus()

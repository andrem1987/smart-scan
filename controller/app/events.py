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
        # Wer darf das Ereignis sehen? Jobs: Besitzer und Admins, Tasten-Scans alle mit Zugriff auf
        # den Scanner; Tastendrücke: Zugriff auf den Scanner; Integrationen: Besitzer und Admins.
        audience = None
        if isinstance(data, dict):
            if kind == "job":
                audience = ("job", data.get("user_id"), data.get("scanner_id"))
            elif kind == "button":
                audience = ("scanner", data.get("scanner_id"))
            elif kind == "integrations":
                audience = ("user", data.get("user_id"))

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
                    if audience is not None and viewer is not None and not _allowed(viewer, audience):
                        continue
                    yield msg
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            self.queues.discard(q)


def _allowed(viewer, audience) -> bool:
    kind = audience[0]
    if kind == "job":
        return viewer.can_see_job(audience[1], audience[2])
    if kind == "scanner":
        return audience[1] is None or viewer.can_use_scanner(audience[1])
    return viewer.is_admin or audience[1] is None or audience[1] == viewer.id


bus = EventBus()

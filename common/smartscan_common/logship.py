"""Schickt die Log-Zeilen von Processor und Agent an den Controller (Anzeige unter System)."""
from __future__ import annotations

import contextlib
import contextvars
import logging
import threading
import time
from collections import deque

# Aktueller Job (kurze ID) des laufenden Threads – damit auch Hilfsfunktionen ohne Job-Bezug
# (Randbereinigung, Lochentfernung …) im Log dem Job zugeordnet werden
current_job: contextvars.ContextVar[str] = contextvars.ContextVar("smartscan_job", default="")


@contextlib.contextmanager
def job_context(job_id: str):
    token = current_job.set((job_id or "")[:8])
    try:
        yield
    finally:
        current_job.reset(token)


FLUSH_SECS = 2.0
BATCH = 500


class LogShipper(logging.Handler):
    """Puffert Log-Einträge und überträgt sie im Hintergrund gebündelt.

    smartscan-Logger ab INFO, alle anderen (z. B. ocrmypdf) erst ab WARNING. Ist der Controller nicht
    erreichbar, bleiben die neuesten Einträge im Puffer und werden später nachgeliefert."""

    def __init__(self, client, path: str = "/api/worker/log", max_buffer: int = 5000):
        super().__init__(level=logging.INFO)
        self.client = client
        self.path = path   # Agents: /api/agent/log, Processoren: /api/worker/log
        self.buf: deque = deque(maxlen=max_buffer)
        self._buf_lock = threading.Lock()
        self.fmt = logging.Formatter()
        threading.Thread(target=self._loop, name="logship", daemon=True).start()

    def emit(self, record: logging.LogRecord):
        if record.name.startswith(("urllib3", "requests", "PIL")):
            return
        if record.levelno < logging.WARNING and not record.name.startswith("smartscan"):
            return
        try:
            msg = record.getMessage()
            if record.exc_info:
                msg += "\n" + self.fmt.formatException(record.exc_info)
            job = current_job.get()
            if job and job not in msg:
                msg = f"Job {job}: {msg}"
            entry = {"t": record.created, "level": record.levelname.lower(), "logger": record.name, "msg": msg[:8000]}
            if job:
                entry["job"] = job
            with self._buf_lock:
                self.buf.append(entry)
        except Exception:  # noqa: BLE001
            pass

    def _loop(self):
        while True:
            time.sleep(FLUSH_SECS)
            self.flush_now()

    def flush_now(self):
        while True:
            with self._buf_lock:
                batch = [self.buf.popleft() for _ in range(min(BATCH, len(self.buf)))]
            if not batch:
                return
            try:
                r = self.client.request("POST", self.path, json={"lines": batch}, timeout=10)
                ok = r.status_code < 300
            except Exception:  # noqa: BLE001
                ok = False
            if not ok:
                with self._buf_lock:   # zurück in den Puffer, Reihenfolge bleibt erhalten
                    for e in reversed(batch):
                        if len(self.buf) < (self.buf.maxlen or 0):
                            self.buf.appendleft(e)
                return

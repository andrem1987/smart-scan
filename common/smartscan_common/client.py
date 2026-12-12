"""HTTP-Client für Agent und Processor zum Controller."""
from __future__ import annotations

import logging
import time

import requests

from .connwatch import ConnectionWatch

log = logging.getLogger("smartscan.client")
CONNECT_TIMEOUT = 6   # Sekunden bis „nicht erreichbar“ – unabhängig vom (längeren) Lese-Timeout


def _not_controller(r: requests.Response) -> bool:
    """Antwort kommt nicht vom Controller (falsche URL, Reverse-Proxy) oder meldet ein Token-Problem.

    Fehlerantworten des Controllers selbst sind JSON ({"detail": …}); alles andere ab HTTP 400 stammt
    von einem anderen Server oder Proxy."""
    if r.status_code in (401, 403, 502, 503, 504):
        return True
    return r.status_code >= 400 and "json" not in (r.headers.get("content-type") or "")


def _rewind(kw: dict):
    """Hochzuladende Dateien vor einem neuen Versuch an den Anfang zurücksetzen (sonst leerer Upload)."""
    files = kw.get("files") or []
    for item in (files.values() if isinstance(files, dict) else files):
        fh = item[1] if isinstance(item, tuple) else item
        if isinstance(fh, tuple):
            fh = fh[1]
        if hasattr(fh, "seek"):
            try:
                fh.seek(0)
            except (OSError, ValueError):
                pass


class ControllerClient:
    def __init__(self, base_url: str, token: str, node_id: str, timeout: int = 30):
        self.base = base_url.rstrip("/")
        self.s = requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {token}", "X-Node-Id": node_id})
        self.timeout = timeout
        self.watch = ConnectionWatch(self.base)

    def url(self, path: str) -> str:
        return f"{self.base}{path}"

    def request(self, method: str, path: str, retries: int = 0, **kw) -> requests.Response:
        t = kw.get("timeout", self.timeout)
        if isinstance(t, (int, float)):
            kw["timeout"] = (min(CONNECT_TIMEOUT, t), t)
        attempt, stale_retry = 0, False
        while True:
            try:
                r = self.s.request(method, self.url(path), **kw)
            except requests.RequestException as exc:
                # Vom Server geschlossene Keep-Alive-Verbindung: einmal sofort neu versuchen, ohne Meldung
                if not stale_retry and isinstance(exc, requests.ConnectionError) and \
                        ("connection aborted" in str(exc).lower() or "remotedisconnected" in str(exc).lower()):
                    stale_retry = True
                    _rewind(kw)
                    continue
                self.watch.fail(exc=exc)
                if attempt >= retries:
                    raise
            else:
                if _not_controller(r):
                    self.watch.fail(response=r)
                else:
                    self.watch.ok()
                if r.status_code < 500 or attempt >= retries:
                    return r
            attempt += 1
            _rewind(kw)
            time.sleep(min(30, 2 ** attempt))

    @property
    def offline(self) -> bool:
        """True, solange der Controller nicht erreichbar ist."""
        return self.watch.failing

    def get_json(self, path: str, **kw):
        r = self.request("GET", path, **kw)
        r.raise_for_status()
        return r.json()

    def post_json(self, path: str, payload=None, **kw):
        r = self.request("POST", path, json=payload or {}, **kw)
        r.raise_for_status()
        return r.json() if r.content else {}

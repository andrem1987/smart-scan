"""HTTP-Client für Agent und Processor zum Controller."""
from __future__ import annotations

import logging
import os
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


class ControllerClient:
    def __init__(self, base_url: str, token: str, node_id: str, timeout: int = 30):
        self.base = base_url.rstrip("/")
        self.s = requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {token}", "X-Node-Id": node_id})
        # Optional: Client-Zertifikat (mTLS, z. B. Traefik mit clientAuth) und eigene CA
        cert, key = os.environ.get("CONTROLLER_CLIENT_CERT"), os.environ.get("CONTROLLER_CLIENT_KEY")
        if cert:
            self.s.cert = (cert, key) if key else cert
        self.verify = os.environ.get("CONTROLLER_CA_BUNDLE") or None
        self.timeout = timeout
        self.watch = ConnectionWatch(self.base)

    def url(self, path: str) -> str:
        return f"{self.base}{path}"

    def request(self, method: str, path: str, retries: int = 0, **kw) -> requests.Response:
        if self.verify:   # je Anfrage: REQUESTS_CA_BUNDLE aus der Umgebung hätte sonst Vorrang
            kw.setdefault("verify", self.verify)
        t = kw.get("timeout", self.timeout)
        if isinstance(t, (int, float)):
            kw["timeout"] = (min(CONNECT_TIMEOUT, t), t)
        attempt = 0
        while True:
            try:
                r = self.s.request(method, self.url(path), **kw)
            except requests.RequestException as exc:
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

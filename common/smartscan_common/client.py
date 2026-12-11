"""HTTP-Client für Agent und Processor zum Controller."""
from __future__ import annotations

import logging
import time

import requests

log = logging.getLogger("smartscan.client")


class ControllerClient:
    def __init__(self, base_url: str, token: str, node_id: str, timeout: int = 30):
        self.base = base_url.rstrip("/")
        self.s = requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {token}", "X-Node-Id": node_id})
        self.timeout = timeout

    def url(self, path: str) -> str:
        return f"{self.base}{path}"

    def request(self, method: str, path: str, retries: int = 0, **kw) -> requests.Response:
        kw.setdefault("timeout", self.timeout)
        attempt = 0
        while True:
            try:
                r = self.s.request(method, self.url(path), **kw)
                if r.status_code >= 500 and attempt < retries:
                    raise requests.ConnectionError(f"HTTP {r.status_code}")
                return r
            except requests.RequestException:
                if attempt >= retries:
                    raise
                attempt += 1
                time.sleep(min(30, 2 ** attempt))

    def get_json(self, path: str, **kw):
        r = self.request("GET", path, **kw)
        r.raise_for_status()
        return r.json()

    def post_json(self, path: str, payload=None, **kw):
        r = self.request("POST", path, json=payload or {}, **kw)
        r.raise_for_status()
        return r.json() if r.content else {}

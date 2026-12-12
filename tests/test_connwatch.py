"""Verbindungsfehler zum Controller: einmal klar melden, dann nur selten erinnern."""
import logging

import requests

from smartscan_common.connwatch import ConnectionWatch, describe


class _R:
    def __init__(self, code, ctype="text/plain"):
        self.status_code, self.headers = code, {"content-type": ctype}


def test_describe():
    u = "http://x:8080"
    assert describe(u, response=_R(404))[0] == "404"
    assert "NODE_TOKEN" in describe(u, response=_R(401))[1]
    assert "Reverse-Proxy" in describe(u, response=_R(502))[1]
    assert describe(u, exc=requests.ConnectionError("Connection refused"))[0] == "refused"
    assert describe(u, exc=requests.ConnectionError("Failed to resolve 'x'"))[0] == "dns"


def test_rate_limit(caplog):
    w = ConnectionWatch("http://x", remind=3600)
    with caplog.at_level(logging.INFO, logger="smartscan.connection"):
        w.ok()
        for _ in range(20):
            w.fail(exc=requests.ConnectionError("Connection refused"))
        w.ok()
        w.ok()
    msgs = [r.getMessage() for r in caplog.records]
    assert len(msgs) == 3, msgs
    assert msgs[0].startswith("Verbunden") and "abgelehnt" in msgs[1] and "wieder erreichbar" in msgs[2]
    assert "20 fehlgeschlagene" in msgs[2]

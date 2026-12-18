"""Systeminfos von Agent/Processor: Sammeln, Melden, Anzeige-IP."""
import os
import sys

from smartscan_common import sysinfo

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_collect_has_basics(tmp_path):
    d = sysinfo.collect({"x": "1"}, str(tmp_path))
    assert d["cores"] >= 1 and d["mem_total"] and d["software"] == {"x": "1"}
    assert d["disk"]["path"] == str(tmp_path) and d["disk"]["free"] > 0
    assert isinstance(d["ips"], list) and "127.0.0.1" not in d["ips"]


def test_docker_net():
    assert sysinfo.is_docker_net("172.18.0.4") and not sysinfo.is_docker_net("192.168.1.5")


def test_post_and_show(tmp_path, monkeypatch):
    import pytest
    pytest.importorskip("fastapi")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NODE_TOKEN", "tok")
    monkeypatch.setenv("AUTH_DISABLED", "1")
    sys.path[:0] = [os.path.join(ROOT, "controller"), os.path.join(ROOT, "common")]
    from fastapi.testclient import TestClient
    from app import config
    from app.main import app
    h = {"Authorization": f"Bearer {config.NODE_TOKEN}", "X-Node-Id": "worker:ocr1"}
    with TestClient(app) as c:
        assert c.post("/api/worker/heartbeat", json={"name": "ocr1"}, headers=h).status_code == 200
        info = sysinfo.collect({"processor": "9.9"}, "/tmp")
        info["ips"] = ["172.18.0.5"]
        # Processor im selben Docker-Netz: Controller sieht 172.x → „Docker-intern“
        r = c.post("/api/worker/sysinfo", json={"sysinfo": info}, headers={**h, "X-Forwarded-For": "172.18.0.5"})
        assert r.json() == {"ok": True}
        w = [n for n in c.get("/api/status").json()["workers"] if n["id"] == "worker:ocr1"][0]
        assert w["ip"] == "172.18.0.5" and w["ip_note"] == "Docker-intern"
        # Über das LAN gesehen → diese Adresse
        c.post("/api/worker/sysinfo", json={"sysinfo": info}, headers={**h, "X-Forwarded-For": "192.168.10.5"})
        d = c.get("/api/nodes/worker:ocr1/sysinfo").json()
        assert d["ip"] == "192.168.10.5" and d["ip_note"] == "" and d["sys"]["software"]["processor"] == "9.9"
        assert d["stats"]["jobs_total"] == 0
        # HOST_IP hat Vorrang
        c.post("/api/worker/sysinfo", json={"sysinfo": {**info, "host_ip": "10.0.0.9"}}, headers=h)
        assert c.get("/api/nodes/worker:ocr1/sysinfo").json()["ip"] == "10.0.0.9"
        # Unbekannter Node: wird ignoriert, nicht angelegt
        assert c.post("/api/worker/sysinfo", json={"sysinfo": {}}, headers={**h, "X-Node-Id": "worker:neu"}).json() == {"ok": False}
        assert c.delete("/api/nodes/worker:ocr1").status_code == 200   # gemeinsame Test-DB sauber halten

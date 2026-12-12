"""Logs der Agents/Processoren: Aufbewahrung nach Tagen und Größe."""
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _mod(monkeypatch):
    # gleiche Umgebung wie test_worker_priority (Controller-Config wird nur einmal importiert)
    os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
    os.environ.update(NODE_TOKEN="tok", ADMIN_PASSWORD="pw", AUTH_DISABLED="1")
    sys.path[:0] = [os.path.join(ROOT, "controller"), os.path.join(ROOT, "common")]
    from app import config, nodelog
    monkeypatch.setattr(config, "DATA_DIR", tempfile.mkdtemp())
    return config, nodelog


def test_purge_and_trim(monkeypatch):
    config, nodelog = _mod(monkeypatch)
    now = time.time()
    nodelog.append("agent:x", [{"t": now - 40 * 86400, "msg": "alt"}, {"t": now - 86400, "msg": "neu"}])
    nodelog.append("worker:y", [{"t": now - 40 * 86400, "msg": "nur alt"}])
    nodelog.purge(30)
    assert [e["msg"] for e in nodelog.tail("agent:x")] == ["neu"]
    assert nodelog.tail("worker:y") == []

    monkeypatch.setattr(config, "LOG_MAX_MB", 1)
    for i in range(30):
        nodelog.append("agent:x", [{"t": now, "msg": f"{i} " + "x" * 1000} for _ in range(50)])
    p = nodelog._path("agent:x")
    assert os.path.getsize(p) <= 1024 * 1024
    assert nodelog.tail("agent:x", 1)[0]["msg"].startswith("29 ")

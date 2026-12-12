"""Processor-Priorität: Ein Job geht an den obersten freien Processor."""
import os
import sys
import tempfile
from datetime import timedelta

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="module")
def app_env():
    tmp = tempfile.mkdtemp()
    os.environ.update(DATA_DIR=tmp, NODE_TOKEN="tok", ADMIN_PASSWORD="pw", AUTH_DISABLED="1")
    sys.path[:0] = [os.path.join(ROOT, "controller"), os.path.join(ROOT, "common")]
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from app import db
    from app.main import app
    with TestClient(app) as c:
        yield c, db


def _claim(c, name, slots=1):
    return c.post("/api/worker/claim", json={"name": name, "slots": slots},
                  headers={"Authorization": "Bearer tok", "X-Node-Id": f"worker:{name}"})


def _queue(db, age=0):
    s = db.SessionLocal()
    j = db.Job(state="queued", profile_name="t", settings={})
    j.updated_at = db.utcnow() - timedelta(seconds=age)
    s.add(j)
    s.commit()
    jid = j.id
    s.close()
    return jid


def _reset(db):
    s = db.SessionLocal()
    s.query(db.Job).delete()
    s.commit()
    s.close()


def test_priority(app_env):
    c, db = app_env
    assert _claim(c, "pi").status_code == 204          # beide melden sich an (noch kein Job)
    assert _claim(c, "server").status_code == 204
    assert c.put("/api/workers/order", json={"ids": ["worker:server", "worker:pi"]}).status_code == 200
    ws = c.get("/api/status").json()["workers"]
    assert [w["id"] for w in ws] == ["worker:server", "worker:pi"] and ws[0]["prio"] == 1

    _queue(db)
    assert _claim(c, "pi").status_code == 204           # Server ist frei → Pi wartet
    r = _claim(c, "server")
    assert r.status_code == 200 and r.json()["job"]

    _queue(db)                                           # Server ist jetzt belegt → Pi darf
    assert _claim(c, "pi").status_code == 200
    _reset(db)


def test_priority_wait_expires(app_env):
    c, db = app_env
    _claim(c, "server")
    _queue(db, age=60)                                   # wartet schon zu lange → jeder darf
    assert _claim(c, "pi").status_code == 200
    _reset(db)


def test_offline_higher_priority_ignored(app_env):
    c, db = app_env
    s = db.SessionLocal()
    n = s.get(db.Node, "worker:server")
    n.last_seen = db.utcnow() - timedelta(minutes=5)
    s.commit()
    s.close()
    _queue(db)
    assert _claim(c, "pi").status_code == 200
    _reset(db)


def test_token_separation(app_env, monkeypatch):
    c, db = app_env
    from app import config
    monkeypatch.setattr(config, "AGENT_TOKEN", "agenttok")
    monkeypatch.setattr(config, "WORKER_TOKEN", "workertok")
    h = lambda tok, nid: {"Authorization": f"Bearer {tok}", "X-Node-Id": nid}
    body = {"name": "x", "slots": 1}
    assert c.post("/api/worker/claim", json=body, headers=h("workertok", "worker:x")).status_code == 204
    assert c.post("/api/worker/claim", json=body, headers=h("agenttok", "worker:x")).status_code == 401
    assert c.post("/api/worker/claim", json=body, headers=h("workertok", "agent:x")).status_code == 403
    assert c.post("/api/agent/poll", json={"name": "a"}, headers=h("workertok", "agent:a")).status_code == 401
    assert c.post("/api/agent/log", json={"lines": []}, headers=h("agenttok", "agent:a")).status_code == 200
    # ältere Agents schicken ihr Log noch an /api/worker/log
    assert c.post("/api/worker/log", json={"lines": []}, headers=h("agenttok", "agent:a")).status_code == 200

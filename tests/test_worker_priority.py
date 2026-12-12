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


def test_benchmark_flow(app_env):
    c, db = app_env
    hb = {"name": "fast", "slots": 1, "ocr_jobs": 2, "features": ["benchmark"]}
    h = lambda nid: {"Authorization": "Bearer tok", "X-Node-Id": nid}
    for name in ("fast", "slow"):
        assert c.post("/api/worker/claim", json=dict(hb, name=name), headers=h(f"worker:{name}")).status_code in (200, 204)
    r = c.post("/api/benchmark", json={"node_ids": ["worker:fast", "worker:slow"], "mode": "schnell"})
    assert r.status_code == 200, r.text
    tasks = {}
    for name in ("fast", "slow"):
        r = c.post("/api/worker/claim", json=dict(hb, name=name), headers=h(f"worker:{name}"))
        tasks[name] = r.json()["benchmark"]
        assert tasks[name]["settings"]["output"]["targets"] == []
    bid = tasks["fast"]["id"]
    assert c.post(f"/api/worker/benchmark/{bid}/progress", json={"percent": 50, "message": "x"},
                  headers=h("worker:fast")).json() == {"cancel": False}
    sc = lambda c_, j, jpm, s: {"concurrency": c_, "ocr_jobs": j, "jobs": c_, "seconds": s, "per_job_s": s,
                                "jobs_per_min": jpm, "pages_per_min": jpm * 3}
    res = {"fast": [sc(1, 4, 6.0, 10), sc(2, 2, 9.0, 13), sc(4, 1, 9.2, 26)],
           "slow": [sc(1, 4, 2.0, 30), sc(2, 2, 2.05, 58)]}
    for name in ("slow", "fast"):
        c.post(f"/api/worker/benchmark/{bid}/result", json={"result": {"system": {"cpus": 4}, "scenarios": res[name]}},
               headers=h(f"worker:{name}"))
    b = c.get("/api/benchmark").json()["benchmark"]
    assert b["state"] == "done"
    assert b["nodes"]["worker:fast"]["recommendation"]["concurrency"] == 2    # 4×1 nur 2 % besser
    assert b["nodes"]["worker:slow"]["recommendation"]["concurrency"] == 1    # 2×2 kaum besser
    assert [p["id"] for p in b["priority"]] == ["worker:fast", "worker:slow"]


def test_stats_survive_job_delete(app_env):
    c, db = app_env
    s = db.SessionLocal()
    from app.services import update_job
    j = db.Job(state="processing", profile_name="t", settings={}, page_count=4, pages_kept=3, documents=[{"n": 1}])
    s.add(j)
    s.commit()
    update_job(s, j, state="done")
    jid = j.id
    s.close()
    before = c.get("/api/stats").json()
    assert before["pages_scanned"] >= 4 and before["jobs"].get("done", 0) >= 1
    assert c.delete(f"/api/jobs/{jid}").status_code == 200
    after = c.get("/api/stats").json()
    assert after["pages_scanned"] == before["pages_scanned"] and after["jobs"] == before["jobs"]
    # Neu verarbeiten: zählt nicht doppelt
    s = db.SessionLocal()
    j2 = db.Job(state="processing", profile_name="t", settings={}, page_count=2, pages_kept=2)
    s.add(j2)
    s.commit()
    update_job(s, j2, state="done")
    update_job(s, j2, state="queued")
    update_job(s, j2, state="done")
    st = s.get(db.JobStat, j2.id)
    assert st.runs == 2
    s.close()
    assert c.get("/api/stats").json()["pages_scanned"] == after["pages_scanned"] + 2

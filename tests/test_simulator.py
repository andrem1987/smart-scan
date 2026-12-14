"""Scanner-Simulator: Testseiten und Start/Stopp im Controller."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "agent"), os.path.join(ROOT, "common")]


def test_stacks_and_modes():
    from smartscan_agent import simpages
    assert len(simpages.stack("gemischt")) == 4
    assert len(simpages.stack("text", 7)) == 7
    assert simpages.stack("trennblatt")[2] == (simpages.blank, simpages.blank)
    front = simpages.stack("gemischt")[0][0]
    for mode, pil in (("Color", "RGB"), ("Gray", "L"), ("Lineart", "1")):
        img = simpages.render(front, dpi=100, width_mm=215.8, height_mm=307, auto_length=False, mode=mode, seed=1, side="front")
        assert img.mode == pil and img.size == (round(215.8 / 25.4 * 100), round(307 / 25.4 * 100))
    img = simpages.render(front, dpi=100, width_mm=215.8, height_mm=307, auto_length=True, mode="Gray", seed=1, side="front")
    assert img.size[1] == round(297 / 25.4 * 100)   # automatische Länge: keine Zugabe


def test_sim_backend_scan(tmp_path):
    from smartscan_agent.backends import SimBackend

    class W:
        reports = []

        def _report(self, *a, **kw):
            self.reports.append(kw.get("pages"))
    b = SimBackend(settings=lambda: {"stack": "text", "sheets": 2})
    cmd = ["scanimage", "-d", "sim", "--format=png", "--mode", "Gray", "--source", "ADF Duplex", "--resolution", "100"]
    n, rc, err = b.run_scan(W(), cmd, str(tmp_path), "job")
    assert n == 4 and rc == 7 and len(os.listdir(tmp_path)) == 4


def test_agent_env_does_not_need_environment(tmp_path):
    from smartscan_agent.backends import SimBackend
    from smartscan_agent.main import Agent
    a = Agent(env={"AGENT_NAME": "Sim", "AGENT_ID": "sim", "SPOOL_DIR": str(tmp_path), "NODE_TOKEN": "x",
                   "CONTROLLER_URL": "http://127.0.0.1:9"}, backend=SimBackend())
    assert a.node_id == "agent:sim" and a.backend.name == "sim"
    a.stop()
    assert a.stopped.is_set()


def test_hide_and_delete_simulator_scanner(tmp_path, monkeypatch):
    import json
    import pytest
    pytest.importorskip("fastapi")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NODE_TOKEN", "tok")
    monkeypatch.setenv("AUTH_DISABLED", "1")
    sys.path.insert(0, os.path.join(ROOT, "controller"))
    from fastapi.testclient import TestClient
    from app import db, simulator
    from app.db import KV, Node, Profile, Scanner
    from app.main import app
    with TestClient(app) as c:
        with db.SessionLocal() as s:
            s.query(Scanner).filter_by(agent_id=simulator.NODE_ID).delete()
            s.merge(Node(id=simulator.NODE_ID, kind="agent", name="Simulator"))
            sc = simulator.ensure_scanner(s)
            p = Profile(name="nur-sim", settings={}, scanner_ids=[sc.id])
            s.add(p)
            s.merge(KV(key="dashboard", value=json.dumps([{"id": "a", "type": "scanner", "config": {"scanner_id": sc.id}},
                                                          {"id": "b", "type": "progress", "config": {}}])))
            simulator.save(s, {"enabled": True})
            sid, pid = sc.id, p.id
        assert any(x["id"] == sid for x in c.get("/api/status").json()["scanners"])
        with db.SessionLocal() as s:
            simulator.save(s, {"enabled": False})
        st = c.get("/api/status").json()
        assert all(x["id"] != sid for x in st["scanners"]) and sid in st["hidden_scanners"]
        assert all(a["id"] != simulator.NODE_ID for a in st["agents"])
        assert all(x["id"] != sid for x in c.get("/api/scanners").json())
        r = c.delete("/api/simulator/scanner")
        assert r.status_code == 200 and r.json()["deleted"] == 1
        with db.SessionLocal() as s:
            assert s.get(Scanner, sid) is None and s.get(Node, simulator.NODE_ID) is not None   # Agent bleibt
            assert [t["id"] for t in json.loads(s.get(KV, "dashboard").value)] == ["b"]
            assert s.get(Profile, pid).scanner_ids == []

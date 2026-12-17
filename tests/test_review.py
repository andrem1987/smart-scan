"""Prüfen vor dem Ablegen: Layout aus der Prüfansicht und Freigabe."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "processor"))


def _p(i, keep=True, **kw):
    return dict(index=i, keep=keep, sheet=i, **kw)


def test_layout_untouched_keeps_auto_split():
    from smartscan_processor.pipeline import Pipeline
    pages = [_p(1), _p(2)]
    docs = [[pages[0]], [pages[1]]]
    assert Pipeline._apply_layout(pages, docs) is docs


def test_layout_order_split_and_removed():
    from smartscan_processor.pipeline import Pipeline
    pages = [_p(1, position=2, split_before=False), _p(2, position=0, split_before=False),
             _p(3, keep=False, position=1, split_before=True), _p(4, position=3, split_before=False)]
    docs = Pipeline._apply_layout(pages, [])
    # Reihenfolge 2, (3 entfernt – Grenze wandert zu 1), 1, 4
    assert [[p["index"] for p in d] for d in docs] == [[2], [1, 4]]


def test_review_api(tmp_path, monkeypatch):
    import pytest
    pytest.importorskip("fastapi")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NODE_TOKEN", "tok")
    monkeypatch.setenv("AUTH_DISABLED", "1")
    sys.path[:0] = [os.path.join(ROOT, "controller"), os.path.join(ROOT, "common")]
    from fastapi.testclient import TestClient
    from app import db
    from app.db import Job, Page
    from app.main import app
    with TestClient(app) as c:
        with db.SessionLocal() as s:
            j = Job(profile_name="T", settings={"output": {"review": True, "targets": []}}, state="processing",
                    documents=[{"n": 1, "files": [], "page_indices": [1, 2]}])
            s.add(j)
            s.flush()
            for i in (1, 2):
                s.add(Page(job_id=j.id, index=i, filename=f"{i}.png"))
            s.commit()
            jid = j.id
        h = {"Authorization": "Bearer tok", "X-Node-Id": "worker:w"}
        assert c.post(f"/api/worker/jobs/{jid}/complete", json={"documents": 1}, headers=h).status_code == 200
        assert c.get(f"/api/jobs/{jid}").json()["state"] == "review"
        # ohne Änderungen freigeben → kein Speicherziel → fertig
        assert c.post(f"/api/jobs/{jid}/approve").json() == {"ok": True, "reprocess": False}
        assert c.get(f"/api/jobs/{jid}").json()["state"] == "done"
        assert c.get(f"/api/jobs/{jid}").json()["editable"] is True
        # erneut prüfen, diesmal mit Änderungen → neu verarbeiten, danach ohne Prüfung ablegen
        with db.SessionLocal() as s:
            s.get(Job, jid).state = "review"
            s.commit()
        r = c.put(f"/api/jobs/{jid}/layout", json={"pages": [
            {"index": 1, "rotate": 90, "position": 1, "split_before": False},
            {"index": 2, "rotate": 0, "position": 0, "split_before": False, "override": "remove"}]})
        assert r.status_code == 200
        assert c.put(f"/api/jobs/{jid}/layout", json={"pages": [{"index": 1, "rotate": 45}]}).status_code == 400
        job = c.get(f"/api/jobs/{jid}").json()
        assert job["layout_dirty"] and job["pages"][0]["rotate"] == 90 and job["pages"][1]["override"] == "remove"
        assert c.post(f"/api/jobs/{jid}/approve").json()["reprocess"] is True
        assert c.get(f"/api/jobs/{jid}").json()["state"] == "queued"
        with db.SessionLocal() as s:
            assert {p.index: p.rotate for p in s.get(Job, jid).pages} == {1: 90, 2: 0}
            s.get(Job, jid).state = "processing"
            s.commit()
        assert c.post(f"/api/worker/jobs/{jid}/complete", json={"documents": 1}, headers=h).status_code == 200
        assert c.get(f"/api/jobs/{jid}").json()["state"] == "done"   # nach Freigabe keine zweite Prüfung
        # Seiten bearbeiten bei einem fertigen Job (Profil mit Prüfschritt): Übernehmen → neu verarbeiten,
        # danach direkt ablegen ohne zweite Prüfung
        assert c.put(f"/api/jobs/{jid}/layout", json={"pages": [{"index": 1, "rotate": 180}]}).status_code == 200
        assert c.post(f"/api/jobs/{jid}/reprocess", json={"reviewed": True}).status_code == 200
        job = c.get(f"/api/jobs/{jid}").json()
        assert job["state"] == "queued" and job["editable"] is False
        assert c.put(f"/api/jobs/{jid}/layout", json={"pages": []}).status_code == 409   # läuft gerade
        with db.SessionLocal() as s:
            s.get(Job, jid).state = "processing"
            s.commit()
        assert c.post(f"/api/worker/jobs/{jid}/complete", json={"documents": 1}, headers=h).status_code == 200
        assert c.get(f"/api/jobs/{jid}").json()["state"] == "done"
        # „Neu verarbeiten“ ohne Editor (Body leer) → Prüfschritt des Profils greift wieder
        assert c.post(f"/api/jobs/{jid}/reprocess").status_code == 200
        with db.SessionLocal() as s:
            s.get(Job, jid).state = "processing"
            s.commit()
        assert c.post(f"/api/worker/jobs/{jid}/complete", json={"documents": 1}, headers=h).status_code == 200
        assert c.get(f"/api/jobs/{jid}").json()["state"] == "review"

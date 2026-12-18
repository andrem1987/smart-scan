"""Benutzer, Rechte, 2FA, Integrationen (Paperless) und Integrationsprofile."""
import os
import socket
import sys
import tempfile
import threading
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(scope="module")
def env():
    os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
    os.environ.update(NODE_TOKEN="tok", ADMIN_PASSWORD="pw", AUTH_DISABLED="1")
    sys.path[:0] = [os.path.join(ROOT, "controller"), os.path.join(ROOT, "common"), ROOT]
    pytest.importorskip("fastapi")
    import uvicorn
    from fastapi.testclient import TestClient
    from tests import fake_paperless
    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(fake_paperless.app, port=port, log_level="warning"))
    threading.Thread(target=srv.run, daemon=True).start()
    for _ in range(50):
        if srv.started:
            break
        time.sleep(0.1)
    from app import config, db
    from app.main import app
    old = config.AUTH_DISABLED
    config.AUTH_DISABLED = False
    with TestClient(app) as c:
        yield c, db, f"http://127.0.0.1:{port}", fake_paperless
    config.AUTH_DISABLED = old
    srv.should_exit = True


def login(c, user, pw):
    c.cookies.clear()
    r = c.post("/api/login", json={"username": user, "password": pw})
    assert r.status_code == 200, r.text
    return r.json()


def test_roles_and_admin_endpoints(env):
    c, db, _, _ = env
    login(c, "admin", "pw")
    assert c.get("/api/me").json()["role"] == "admin"
    assert c.post("/api/admin/users", json={"username": "uli", "password": "ulipass12", "role": "user"}).status_code == 200
    assert c.post("/api/admin/users", json={"username": "uli", "password": "x" * 9}).status_code == 409
    login(c, "uli", "ulipass12")
    assert c.get("/api/admin/users").status_code == 403
    assert c.get("/api/targets").json() == []                     # nur eigene Speicherziele
    assert c.post("/api/scanners", json={"name": "x", "agent_id": "a", "device": "d"}).status_code == 403
    pid = c.post("/api/profiles", json={"name": "Std", "kind": "standard"}).json()["id"]   # eigenes Profil
    assert [p for p in c.get("/api/profiles").json() if p["id"] == pid][0]["owner_id"] == c.get("/api/me").json()["id"]
    assert c.delete(f"/api/profiles/{pid}").status_code == 200
    assert c.get("/api/status").status_code == 200
    c.cookies.clear()
    assert c.get("/api/status").status_code == 401


def test_last_admin_protected(env):
    c, *_ = env
    login(c, "admin", "pw")
    me = c.get("/api/me").json()
    r = c.put(f"/api/admin/users/{me['id']}", json={"username": "admin", "role": "user"})
    assert r.status_code == 409


def test_totp_login(env):
    c, db, *_ = env
    from app.db import User
    from app.users import totp_now, totp_secret
    login(c, "admin", "pw")
    c.post("/api/admin/users", json={"username": "tina", "password": "tinapass1"})
    login(c, "tina", "tinapass1")
    setup = c.post("/api/account/totp/setup").json()
    r = c.post("/api/account/totp/enable", json={"ticket": setup["ticket"], "code": totp_now(setup["secret"])})
    codes = r.json()["recovery_codes"]
    assert len(codes) == 8
    c.cookies.clear()
    step = c.post("/api/login", json={"username": "tina", "password": "tinapass1"}).json()
    assert step["mfa"] == "totp" and c.get("/api/me").status_code == 401
    assert c.post("/api/login/totp", json={"ticket": step["ticket"], "code": "000000"}).status_code == 401
    assert c.post("/api/login/totp", json={"ticket": step["ticket"], "code": codes[0]}).status_code == 200
    assert c.get("/api/me").json()["user"] == "tina"
    # Wiederherstellungscode nur einmal
    c.cookies.clear()
    step = c.post("/api/login", json={"username": "tina", "password": "tinapass1"}).json()
    assert c.post("/api/login/totp", json={"ticket": step["ticket"], "code": codes[0]}).status_code == 401
    with db.SessionLocal() as s:
        sec = totp_secret(s.query(User).filter_by(username="tina").one())
    assert c.post("/api/login/totp", json={"ticket": step["ticket"], "code": totp_now(sec)}).status_code == 200


def test_integration_profile_flow(env):
    c, db, url, fp = env
    login(c, "admin", "pw")
    c.post("/api/admin/users", json={"username": "ida", "password": "idapass12"})
    login(c, "ida", "idapass12")
    cfg = {"url": url, "token": "test-token", "verify_tls": True}
    assert c.post("/api/integrations/test", json={"type": "paperless", "config": {**cfg, "token": "x"}}).status_code == 400
    t = c.post("/api/integrations/test", json={"type": "paperless", "config": cfg}).json()
    assert t["meta"]["version"] == "2.13.5" and t["counts"]["tags"] >= 2
    i = c.post("/api/integrations", json={"type": "paperless", "name": "PL", "config": cfg}).json()
    assert i["config"]["token"] != "test-token"            # maskiert
    o = c.post(f"/api/integrations/{i['id']}/objects", json={"kind": "tags", "name": "Neu-Tag"}).json()
    again = c.post(f"/api/integrations/{i['id']}/objects", json={"kind": "tags", "name": "neu-tag"}).json()
    assert o["id"] == again["id"]                            # kein Duplikat
    p = c.post("/api/profiles", json={"name": "PL-Rechnung", "kind": "integration", "integration_id": i["id"],
                                      "settings": {"output": {"filename": "{date}_{correspondent}_{tags}",
                                                              "targets": [{"target_id": 999}]}}})
    assert p.status_code == 200, p.text
    prof = next(x for x in c.get("/api/profiles").json() if x["id"] == p.json()["id"])
    assert prof["kind"] == "integration" and prof["settings"]["output"]["targets"] == []
    # andere Benutzer sehen das Profil nicht und dürfen die Integration nicht nutzen
    login(c, "uli", "ulipass12")
    assert all(x["id"] != prof["id"] for x in c.get("/api/profiles").json())
    assert c.get(f"/api/integrations/{i['id']}").status_code == 404
    # Integrationsprofile lassen sich keiner Taste zuweisen
    login(c, "admin", "pw")
    r = c.post("/api/scanners", json={"name": "S", "agent_id": "agent:x", "device": "d",
                                      "buttons": [{"button": "scan", "function": None, "profile_id": prof["id"]}]})
    assert r.status_code == 400 and "Integrationsprofil" in r.json()["detail"]
    # Löschen der Integration blockiert, solange ein Profil sie nutzt
    login(c, "ida", "idapass12")
    assert c.delete(f"/api/integrations/{i['id']}").status_code == 409


def test_integration_delivery(env):
    c, db, url, fp = env
    from app import integrations as ireg
    from app.delivery import _IntegrationUpload
    from app.services import integration_vars
    from app.db import Integration, Job
    with db.SessionLocal() as s:
        integ = s.query(Integration).filter_by(name="PL").one()
        values = ireg.resolve_values(integ, {"correspondent": 1, "document_type": None, "tags": [1, 2]})
    assert values["correspondent"]["names"] == ["Stadtwerke"] and values["document_type"]["ids"] == []
    job = Job(trigger={"integration": {"id": 1, "type": "paperless", "name": "PL", "values": values}})
    assert integration_vars(job) == {"correspondent": "Stadtwerke", "document_type": "", "tags": "Steuer 2026, Inbox"}
    pdf = tempfile.NamedTemporaryFile(suffix=".pdf", delete=False)
    pdf.write(b"%PDF-1.4 test")
    pdf.close()
    before = len(fp.UPLOADS)
    out = _IntegrationUpload(ireg.get("paperless"), values).upload_many(
        {"url": url, "token": "test-token", "verify_tls": True}, [(pdf.name, "a.pdf"), (pdf.name, "a.txt")], "")
    assert out[0]["ok"] and out[0]["file"] == "a.pdf" and len(fp.UPLOADS) == before + 1
    up = fp.UPLOADS[-1]
    assert up["correspondent"] == "1" and up["document_type"] is None and up["tags"] == ["1", "2"]


def test_naming_extra_vars():
    sys.path.insert(0, os.path.join(ROOT, "common"))
    from datetime import datetime
    from smartscan_common import naming
    name = naming.render_basename("{date}_{correspondent}_{tags}", now=datetime(2026, 12, 13), profile="p",
                                  extra={"correspondent": "Stadt/werke", "tags": ""})
    assert name == "2026-12-13_Stadt_werke_"


def test_paperless_error_messages_and_version_negotiation(env):
    c, db, url, fp = env
    from smartscan_common import paperless_api as pl
    cfg = {"url": url, "token": "test-token", "verify_tls": True}
    # neuere Paperless lehnt Anfragen ohne passende API-Version mit 406 ab → Version wird ausgehandelt
    fp.MIN_VERSION = 5
    pl._API_VERSION.clear()
    try:
        r = pl.request(cfg, "GET", "/api/tags/", what="Tags")
        assert r.status_code == 200 and pl._API_VERSION[url] == 9
        login(c, "ida", "idapass12")
        assert c.post("/api/integrations/test", json={"type": "paperless", "config": cfg}).status_code == 200
    finally:
        fp.MIN_VERSION = None
        pl._API_VERSION.clear()

    # Paperless-ngx 3.x: API-Wurzel antwortet immer 406, ohne Version gilt Version 10
    fp.V3 = True
    try:
        t = c.post("/api/integrations/test", json={"type": "paperless", "config": cfg})
        assert t.status_code == 200, t.text
        assert t.json()["meta"]["user"] == "andre" and not pl._API_VERSION
        from smartscan_common.targets import TARGETS
        assert "Token gültig" in TARGETS["paperless"].test(cfg)
    finally:
        fp.V3 = False

    def err(cfg_, path="/api/ui_settings/"):
        with pytest.raises(pl.PaperlessError) as e:
            pl.json_of(pl.request(cfg_, "GET", path, what="Verbindungstest"), "Verbindungstest")
        return str(e.value)

    m = err({**cfg, "token": "falsch"})
    assert "HTTP 401" in m and "API-Token" in m and "Invalid token" in m
    m = err(cfg, "/api/gibtsnicht/")
    assert "HTTP 404" in m and "Basis-URL" in m
    m = err({**cfg, "url": url + "/html"}, "/x")
    assert "HTML-Seite" in m and "Authentik" in m
    m = err({**cfg, "url": "http://127.0.0.1:1"})
    assert "nicht erreichbar" in m and "Verbindung abgelehnt" in m
    m = err({**cfg, "url": "paperless.local"})
    assert "http://" in m
    # über die API kommt der Text beim Benutzer an
    r = c.post("/api/integrations/test", json={"type": "paperless", "config": {**cfg, "token": "falsch"}})
    assert r.status_code == 400 and "API-Token" in r.json()["detail"]


def test_integration_auto_refresh(env):
    c, db, url, fp = env
    from datetime import timedelta
    from app import api_integrations as ai
    from app.db import Integration, utcnow
    login(c, "ida", "idapass12")
    iid = next(i["id"] for i in c.get("/api/integrations").json() if i["name"] == "PL")
    fp.DB["tags"].append({"id": 77, "name": "Neu in Paperless", "document_count": 0})
    try:
        # frisch abgeglichen → nichts passiert
        with db.SessionLocal() as s:
            s.get(Integration, iid).synced_at = utcnow()
            s.commit()
        ai._last_try.clear()
        r = c.post("/api/integrations/refresh?max_age=300").json()
        tags = next(i for i in r if i["id"] == iid)["objects"]["tags"]
        assert all(t["id"] != 77 for t in tags)
        # älter als 5 Minuten → Abgleich holt den neuen Tag
        with db.SessionLocal() as s:
            s.get(Integration, iid).synced_at = utcnow() - timedelta(minutes=6)
            s.commit()
        r = c.post("/api/integrations/refresh?max_age=300").json()
        assert any(t["id"] == 77 for t in next(i for i in r if i["id"] == iid)["objects"]["tags"])
        # Hintergrund: gleich danach nicht schon wieder
        with db.SessionLocal() as s:
            items = list(s.query(Integration).filter_by(id=iid))
            assert ai.refresh_stale(s, items, 15 * 60) == []
    finally:
        fp.DB["tags"] = [t for t in fp.DB["tags"] if t["id"] != 77]


def test_api_keys_read_only(env):
    """API-Schlüssel: nur /api/v1, nur lesen, Rechte des Benutzers, widerrufbar."""
    c, db, *_ = env
    from app.db import Job, Node, Scanner
    from app.db import utcnow
    login(c, "admin", "pw")
    c.post("/api/admin/users", json={"username": "kai", "password": "kaipass12"})
    with db.SessionLocal() as s:
        s.add(Node(id="agent:hk", kind="agent", name="pi", last_seen=utcnow(),
                   info={"devices": [{"name": "fujitsu:x:1"}], "states": {"fujitsu:x:1": {"power_save": True, "function": 2}}}))
        sc = Scanner(name="Büro", agent_id="agent:hk", device="fujitsu:x:1", vendor="FUJITSU", model="fi-6130dj")
        s.add(sc)
        s.flush()
        s.add(Job(id="j-admin-000001", scanner_id=sc.id, scanner_name="Büro", profile_name="P", state="done", user_id=1))
        s.add(Job(id="j-button-00001", scanner_id=sc.id, scanner_name="Büro", profile_name="P", state="done"))
        s.commit()
        sid = sc.id
    login(c, "kai", "kaipass12")
    r = c.post("/api/account/api-keys", json={"name": "Home Assistant"}).json()
    key, kid = r["key"], r["id"]
    assert key.startswith("ssk_") and r["prefix"] == key[:8]
    assert "key" not in c.get("/api/account/api-keys").json()[0]          # Klartext nur einmal
    c.cookies.clear()
    h = {"Authorization": f"Bearer {key}"}
    st = c.get(f"/api/v1/scanners/{sid}", headers=h).json()
    assert st["state"] == "standby" and st["standby"] and st["power"] and st["online"] and st["function"] == 2
    assert st["last_job"]["id"] == "j-button-00001"                       # fremder Job (Admin) unsichtbar
    assert c.get("/api/v1/scanners/büro", headers={"X-API-Key": key}).json()["id"] == sid
    assert c.get("/api/v1/status", headers=h).json()["scanners"]["standby"] >= 1
    assert [j["id"] for j in c.get(f"/api/v1/jobs?scanner_id={sid}", headers=h).json()] == ["j-button-00001"]
    assert c.get("/api/v1/jobs/j-admin-000001", headers=h).status_code == 404
    # nur /api/v1 – keine anderen Endpunkte, nichts ändern
    assert c.get("/api/status", headers=h).status_code == 401
    assert c.post("/api/scan", headers=h, json={"scanner_id": sid, "profile_id": 1}).status_code == 401
    assert c.get("/api/v1/status", headers={"Authorization": "Bearer ssk_falsch"}).status_code == 401
    # widerrufen
    login(c, "kai", "kaipass12")
    assert c.delete(f"/api/account/api-keys/{kid}").status_code == 200
    c.cookies.clear()
    assert c.get("/api/v1/status", headers=h).status_code == 401
    with db.SessionLocal() as s:   # aufräumen (gemeinsame Test-DB)
        for j in ("j-admin-000001", "j-button-00001"):
            s.delete(s.get(Job, j))
        s.delete(s.get(Scanner, sid))
        s.delete(s.get(Node, "agent:hk"))
        s.commit()


def test_scanner_permissions(env):
    """Scanner-Zugriff je Benutzer: Status, Scannerliste, Profile, Jobs, Scan starten, Dashboard, API v1, Ereignisse."""
    c, db, *_ = env
    from app.db import Job, Node, Profile, Scanner, User, utcnow
    from app.events import _allowed
    from app.users import Viewer
    login(c, "admin", "pw")
    with db.SessionLocal() as s:
        s.add(Node(id="agent:perm", kind="agent", name="pi", last_seen=utcnow(),
                   info={"devices": [{"name": "dev:a"}, {"name": "dev:b"}], "states": {}}))
        a = Scanner(name="Perm A", agent_id="agent:perm", device="dev:a")
        b = Scanner(name="Perm B", agent_id="agent:perm", device="dev:b")
        s.add_all([a, b])
        s.flush()
        pg = Profile(name="Perm global", settings={}, scanner_ids=[])
        pa = Profile(name="Perm nur A", settings={}, scanner_ids=[a.id])
        pb = Profile(name="Perm nur B", settings={}, scanner_ids=[b.id])
        s.add_all([pg, pa, pb])
        s.commit()
        A, B, PG, PB = a.id, b.id, pg.id, pb.id
    uid = c.post("/api/admin/users", json={"username": "rita", "password": "ritapass1", "scanner_access": "selected",
                                           "scanner_ids": [A]}).json()["id"]
    assert [u for u in c.get("/api/admin/users").json() if u["id"] == uid][0]["scanner_ids"] == [A]
    with db.SessionLocal() as s:
        for jid, sid, user in (("perm-btn-a", A, None), ("perm-btn-b", B, None), ("perm-own-b", B, uid),
                               ("perm-adm-a", A, 1)):
            s.add(Job(id=jid, scanner_id=sid, scanner_name="x", profile_name="P", state="done", user_id=user))
        s.commit()
    login(c, "rita", "ritapass1")
    assert c.get("/api/me").json()["scanners_restricted"] is True
    assert [x["id"] for x in c.get("/api/status").json()["scanners"] if x["name"].startswith("Perm")] == [A]
    assert [x["id"] for x in c.get("/api/scanners").json() if x["name"].startswith("Perm")] == [A]
    names = {p["name"] for p in c.get("/api/profiles").json()}
    assert {"Perm global", "Perm nur A"} <= names and "Perm nur B" not in names
    ids = {j["id"] for j in c.get("/api/jobs?limit=500").json()}
    assert {"perm-btn-a", "perm-own-b"} <= ids and not ids & {"perm-btn-b", "perm-adm-a"}
    assert c.get("/api/jobs/perm-btn-b").status_code == 404
    assert c.get("/api/jobs/perm-own-b").status_code == 200        # eigene Jobs bleiben sichtbar
    assert c.post("/api/scan", json={"scanner_id": B, "profile_id": PG}).status_code == 403
    assert c.post("/api/scan", json={"scanner_id": A, "profile_id": PB}).status_code == 403
    assert c.post("/api/scan", json={"scanner_id": A, "profile_id": PG}).status_code != 403   # erlaubt (ggf. „nicht bereit“)
    # Dashboard: Kachel für B wird ausgeblendet, beim Speichern aber nicht gelöscht
    with db.SessionLocal() as s:
        from app.db import KV
        import json as _json
        s.merge(KV(key=f"dashboard:u{uid}", value=_json.dumps([
            {"id": "ta", "type": "scanner", "w": 1, "x": None, "config": {"scanner_id": A}},
            {"id": "tb", "type": "scanner", "w": 1, "x": None, "config": {"scanner_id": B}}])))
        s.commit()
    assert [t["id"] for t in c.get("/api/dashboard").json()["tiles"]] == ["ta"]
    c.put("/api/dashboard", json={"tiles": [{"id": "ta", "type": "scanner", "w": 2, "config": {"scanner_id": A}},
                                            {"id": "tx", "type": "scanner", "w": 1, "config": {"scanner_id": B}}]})
    # API v1 mit Schlüssel
    key = c.post("/api/account/api-keys", json={"name": "t"}).json()["key"]
    h = {"Authorization": f"Bearer {key}"}
    assert [x["id"] for x in c.get("/api/v1/scanners", headers=h).json() if x["name"].startswith("Perm")] == [A]
    assert c.get(f"/api/v1/scanners/{B}", headers=h).status_code == 404
    assert c.get("/api/v1/jobs/perm-btn-b", headers=h).status_code == 404
    # Ereignisse
    v = Viewer(uid, "rita", "user", frozenset({A}))
    assert _allowed(v, ("job", None, A)) and not _allowed(v, ("job", None, B)) and _allowed(v, ("job", uid, B))
    assert _allowed(v, ("scanner", A)) and not _allowed(v, ("scanner", B))
    # wieder alle Scanner → B-Kachel ist noch da, neue Kachel für B wurde nicht angelegt
    login(c, "admin", "pw")
    u = [x for x in c.get("/api/admin/users").json() if x["id"] == uid][0]
    c.put(f"/api/admin/users/{uid}", json={"username": u["username"], "role": "user", "scanner_access": "all"})
    login(c, "rita", "ritapass1")
    tiles = c.get("/api/dashboard").json()["tiles"]
    assert [t["id"] for t in tiles] == ["ta", "tb"] and tiles[0]["w"] == 2
    assert {"perm-btn-b"} <= {j["id"] for j in c.get("/api/jobs?limit=500").json()}
    # ohne scanner_access im Body bleibt die Einstellung unverändert
    login(c, "admin", "pw")
    c.put(f"/api/admin/users/{uid}", json={"username": u["username"], "role": "user"})
    with db.SessionLocal() as s:
        assert s.get(User, uid).scanner_ids is None
        for jid in ("perm-btn-a", "perm-btn-b", "perm-own-b", "perm-adm-a"):
            s.delete(s.get(Job, jid))
        for p in s.query(Profile).filter(Profile.name.like("Perm%")):
            s.delete(p)
        s.delete(s.get(Scanner, A)); s.delete(s.get(Scanner, B)); s.delete(s.get(Node, "agent:perm"))
        s.commit()


def test_own_targets_and_profiles(env):
    """Eigene Speicherziele und eigene Profile: nur für den Besitzer, gemeinsame nur für Admin-Profile."""
    c, db, *_ = env
    from app.db import Profile, Target
    login(c, "admin", "pw")
    gid = c.post("/api/targets", json={"name": "Gemeinsam", "type": "webdav", "config": {"url": "https://x"}}).json()["id"]
    c.post("/api/admin/users", json={"username": "olga", "password": "olgapass1"})
    c.post("/api/admin/users", json={"username": "paul", "password": "paulpass1"})
    login(c, "olga", "olgapass1")
    assert "local" not in {t["type"] for t in c.get("/api/target-types").json()}
    assert c.post("/api/targets", json={"name": "Platte", "type": "local", "config": {"path": "/"}}).status_code == 403
    tid = c.post("/api/targets", json={"name": "Meine Cloud", "type": "webdav",
                                       "config": {"url": "https://cloud", "password": "geheim"}}).json()["id"]
    lst = c.get("/api/targets").json()
    assert [t["id"] for t in lst] == [tid] and lst[0]["own"] and lst[0]["config"]["password"] != "geheim"
    prof = {"name": "Olgas Briefe", "kind": "standard",
            "settings": {"output": {"targets": [{"target_id": tid, "path": "{year}"}]}}}
    pid = c.post("/api/profiles", json=prof).json()["id"]
    bad = dict(prof, name="x", settings={"output": {"targets": [{"target_id": gid, "path": ""}]}})
    assert c.post("/api/profiles", json=bad).status_code == 400          # gemeinsames Ziel nicht in eigenem Profil
    assert c.put(f"/api/targets/{gid}", json={"name": "y", "type": "webdav", "config": {}}).status_code == 404
    # anderer Benutzer sieht weder Ziel noch Profil
    login(c, "paul", "paulpass1")
    assert c.get("/api/targets").json() == []
    assert pid not in {p["id"] for p in c.get("/api/profiles").json()}
    assert c.put(f"/api/targets/{tid}", json={"name": "z", "type": "webdav", "config": {}}).status_code == 404
    assert c.post("/api/targets/test", json={"id": tid, "type": "webdav", "config": {}}).status_code == 404
    assert c.delete(f"/api/profiles/{pid}").status_code in (403, 404)
    # Admin: nur gemeinsame Ziele; Benutzerziel nicht in gemeinsamen Profilen; eigenes Profil keiner Taste
    login(c, "admin", "pw")
    assert tid not in {t["id"] for t in c.get("/api/targets").json()}
    assert pid not in {p["id"] for p in c.get("/api/profiles").json()}
    adm = dict(prof, name="Admin mit Benutzerziel")
    assert c.post("/api/profiles", json=adm).status_code == 400
    r = c.post("/api/scanners", json={"name": "Own T", "agent_id": "agent:none", "device": "d:own",
                                     "buttons": [{"button": "scan", "profile_id": pid}]})
    assert r.status_code == 400 and "persönliches Profil" in r.json()["detail"]
    # Benutzer löschen → seine Ziele und Profile verschwinden
    olga = [u for u in c.get("/api/admin/users").json() if u["username"] == "olga"][0]
    assert olga["targets"] == 1
    assert c.delete(f"/api/admin/users/{olga['id']}").status_code == 200
    with db.SessionLocal() as s:
        assert s.get(Target, tid) is None and s.get(Profile, pid) is None
    c.delete(f"/api/targets/{gid}")

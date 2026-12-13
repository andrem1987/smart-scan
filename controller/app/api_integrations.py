"""API: Integrationen eines Benutzers (z. B. Paperless-ngx)."""
from __future__ import annotations

import threading
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config, db
from . import integrations as reg
from .db import Integration, Profile, utcnow
from .security import MASK, decrypt, encrypt
from .users import Viewer, current_user

router = APIRouter(prefix="/api", tags=["integrations"], dependencies=[Depends(current_user)])


def store_cfg(impl, new: dict, old: dict | None = None) -> dict:
    old, out = old or {}, {}
    for f in impl.fields:
        k = f["name"]
        v = new.get(k, f.get("default"))
        if k in impl.secret_fields():
            out[k] = old.get(k, "") if v == MASK else (encrypt(str(v)) if v else "")
        else:
            out[k] = v
    return out


def reveal_cfg(impl, cfg: dict) -> dict:
    return {k: decrypt(v) if k in impl.secret_fields() else v for k, v in (cfg or {}).items()}


def _mask(impl, cfg: dict) -> dict:
    return {k: (MASK if k in impl.secret_fields() and v else v) for k, v in (cfg or {}).items()}


def integration_dict(i: Integration, s=None, full: bool = True) -> dict:
    impl = reg.get(i.type)
    objs = i.objects or {}
    d = {"id": i.id, "type": i.type, "type_label": impl.label, "name": i.name, "status": i.status, "error": i.error,
         "meta": i.meta or {}, "synced_at": i.synced_at.isoformat() if i.synced_at else None,
         "created_at": i.created_at.isoformat(), "config": _mask(impl, i.config),
         "counts": {k["key"]: len(objs.get(k["key"], [])) for k in impl.object_kinds}}
    if full:
        d["objects"] = objs
    if s is not None:
        d["profiles"] = [{"id": p.id, "name": p.name}
                         for p in s.scalars(select(Profile).where(Profile.integration_id == i.id))]
    return d


def own(s, iid: int, viewer: Viewer) -> Integration:
    i = s.get(Integration, iid)
    if not i or i.user_id != viewer.id:
        raise HTTPException(404, "Integration nicht gefunden")
    return i


def _err(exc: Exception):
    raise HTTPException(400, str(exc))


@router.get("/integration-types")
def integration_types():
    return reg.schemas()


@router.get("/integrations")
def list_integrations(viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    return [integration_dict(i, s)
            for i in s.scalars(select(Integration).where(Integration.user_id == viewer.id).order_by(Integration.name))]


@router.get("/integrations/{iid}")
def get_integration(iid: int, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    return integration_dict(own(s, iid, viewer), s)


class TestIn(BaseModel):
    type: str
    config: dict
    id: int | None = None   # bei bestehender Integration: maskierte Secrets übernehmen


@router.post("/integrations/test")
def test_integration(body: TestIn, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    try:
        impl = reg.get(body.type)
        old = own(s, body.id, viewer).config if body.id else {}
        cfg = reveal_cfg(impl, store_cfg(impl, body.config, old))
        meta = impl.test(cfg)
        objects = impl.sync(cfg)
    except reg.IntegrationError as exc:
        _err(exc)
    return {"meta": meta, "counts": {k: len(v) for k, v in objects.items()}}


class IntegrationIn(BaseModel):
    type: str
    name: str
    config: dict


def _connect(i: Integration):
    """Verbindung prüfen, Metadaten und Objekte holen – Fehler landen in status/error."""
    impl = reg.get(i.type)
    cfg = reveal_cfg(impl, i.config)
    try:
        i.meta = impl.test(cfg)
        i.objects = impl.sync(cfg)
        i.status, i.error, i.synced_at = "ok", "", utcnow()
    except reg.IntegrationError as exc:
        i.status, i.error = "error", str(exc)[:500]


# ------------------------------------------------- automatischer Abgleich
_busy: set[int] = set()            # laufende Abgleiche (je Integration nur einer)
_last_try: dict[int, float] = {}   # letzter Versuch – auch fehlgeschlagene, damit nicht jede Minute neu probiert wird
_lock = threading.Lock()


def _due(i: Integration, max_age: float) -> bool:
    # synced_at ist UTC ohne Zeitzone → Alter über utcnow() berechnen, nicht über .timestamp()
    age_sync = (utcnow() - i.synced_at).total_seconds() if i.synced_at else float("inf")
    age_try = time.time() - _last_try[i.id] if i.id in _last_try else float("inf")
    return min(age_sync, age_try) >= max_age


def refresh_stale(s: Session, items, max_age: float) -> list[int]:
    """Integrationen abgleichen, deren letzter Abgleich (bzw. Versuch) älter als max_age Sekunden ist."""
    done = []
    for i in items:
        with _lock:
            if i.id in _busy or not _due(i, max_age):
                continue
            _busy.add(i.id)
            _last_try[i.id] = time.time()
        try:
            _connect(i)
            s.commit()
            done.append(i.id)
        except Exception as exc:  # noqa: BLE001
            s.rollback()
            print(f"[integrationen] Abgleich „{i.name}“ fehlgeschlagen: {exc}", flush=True)
        finally:
            with _lock:
                _busy.discard(i.id)
    return done


def sync_loop():
    """Hintergrund-Abgleich aller Integrationen alle INTEGRATION_SYNC_MINUTES Minuten."""
    from .events import bus
    time.sleep(20)
    while True:
        try:
            if config.INTEGRATION_SYNC_MINUTES:
                with db.SessionLocal() as s:
                    items = list(s.scalars(select(Integration)))
                    for iid in refresh_stale(s, items, config.INTEGRATION_SYNC_MINUTES * 60 - 30):
                        i = s.get(Integration, iid)
                        bus.publish("integrations", {"user_id": i.user_id, "id": iid})
        except Exception as exc:  # noqa: BLE001
            print(f"[integrationen] {exc}", flush=True)
        time.sleep(60)


@router.post("/integrations/refresh")
def refresh_integrations(max_age: int = 300, viewer: Viewer = Depends(current_user),
                         s: Session = Depends(db.get_session)):
    """Beim Öffnen der Übersicht: eigene Integrationen abgleichen, wenn der letzte Abgleich älter als max_age s ist."""
    if not viewer.id:
        return []
    items = list(s.scalars(select(Integration).where(Integration.user_id == viewer.id)))
    refresh_stale(s, items, max(60, max_age))
    return [integration_dict(i, s) for i in items]


@router.post("/integrations")
def create_integration(body: IntegrationIn, viewer: Viewer = Depends(current_user),
                       s: Session = Depends(db.get_session)):
    if not viewer.id:
        raise HTTPException(400, "Integrationen brauchen ein Benutzerkonto (AUTH_DISABLED ist aktiv)")
    try:
        impl = reg.get(body.type)
    except reg.IntegrationError as exc:
        _err(exc)
    for f in impl.fields:
        if f.get("required") and not body.config.get(f["name"]):
            raise HTTPException(400, f"„{f['label']}“ fehlt")
    i = Integration(user_id=viewer.id, type=body.type, name=(body.name or impl.label).strip()[:120],
                    config=store_cfg(impl, body.config))
    _connect(i)
    if i.status != "ok":
        raise HTTPException(400, i.error)
    s.add(i)
    s.commit()
    return integration_dict(i, s)


@router.put("/integrations/{iid}")
def update_integration(iid: int, body: IntegrationIn, viewer: Viewer = Depends(current_user),
                       s: Session = Depends(db.get_session)):
    i = own(s, iid, viewer)
    impl = reg.get(i.type)
    i.name = (body.name or i.name).strip()[:120]
    i.config = store_cfg(impl, body.config, i.config)
    _connect(i)
    s.commit()
    if i.status != "ok":
        raise HTTPException(400, i.error)
    return integration_dict(i, s)


@router.post("/integrations/{iid}/sync")
def sync_integration(iid: int, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    i = own(s, iid, viewer)
    _connect(i)
    s.commit()
    if i.status != "ok":
        raise HTTPException(400, i.error)
    return integration_dict(i, s)


class ObjectIn(BaseModel):
    kind: str
    name: str


@router.post("/integrations/{iid}/objects")
def create_object(iid: int, body: ObjectIn, viewer: Viewer = Depends(current_user),
                  s: Session = Depends(db.get_session)):
    i = own(s, iid, viewer)
    impl = reg.get(i.type)
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Name fehlt")
    objs = dict(i.objects or {})
    existing = next((o for o in objs.get(body.kind, []) if o.get("name", "").lower() == name.lower()), None)
    if existing:
        return existing   # gibt es schon – kein Duplikat anlegen
    try:
        o = impl.create_object(reveal_cfg(impl, i.config), body.kind, name)
    except reg.IntegrationError as exc:
        _err(exc)
    objs[body.kind] = sorted([*objs.get(body.kind, []), o], key=lambda x: x.get("name", "").lower())
    i.objects = objs
    s.commit()
    return o


@router.delete("/integrations/{iid}")
def delete_integration(iid: int, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    i = own(s, iid, viewer)
    used = list(s.scalars(select(Profile).where(Profile.integration_id == i.id)))
    if used:
        raise HTTPException(409, "Wird noch von Profilen verwendet: " + ", ".join(p.name for p in used))
    s.delete(i)
    s.commit()
    return {"ok": True}

"""API für Scan-Agents (Raspberry Pi o. ä.)."""
from __future__ import annotations

import os
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import db
from .db import Job, Node, Page, Profile, Scanner, utcnow
from .events import bus
from .security import require_node
from .services import (FINAL_STATES, add_event, agent_job_payload, create_job, job_dir, pop_commands, scan_params,
                       update_job)

router = APIRouter(prefix="/api/agent", tags=["agent"])


class PollIn(BaseModel):
    name: str
    version: str = ""
    hostname: str = ""
    devices: list[dict] = []
    states: dict[str, dict] = {}


def _agent(s: Session, node_id: str) -> Node:
    n = s.get(Node, node_id)
    if not n:
        raise HTTPException(404, "Agent unbekannt – zuerst /poll aufrufen")
    return n


@router.post("/poll")
def poll(body: PollIn, node_id: str = Depends(require_node), s: Session = Depends(db.get_session)):
    n = s.get(Node, node_id)
    first = n is None
    if first:
        n = Node(id=node_id, kind="agent", name=body.name)
        s.add(n)
    old_states = (n.info or {}).get("states", {})
    info = dict(n.info or {})
    info["devices"] = body.devices
    info["states"] = body.states
    n.info = info
    n.name, n.version, n.hostname, n.last_seen = body.name, body.version, body.hostname, utcnow()
    rebound = _rebind_port_named(s, node_id, body.devices)
    s.commit()
    if first or old_states != body.states or rebound:
        bus.publish("status", {"agent": node_id})
    return {"commands": pop_commands(node_id), "config_version": db.config_version(s)}


def _backend(name: str) -> str:
    return name.split(":", 1)[0]


def _rebind_port_named(s: Session, node_id: str, devices: list[dict]) -> bool:
    """Manche Backends (z. B. canon_dr, pixma, genesys) benennen Geräte nach dem USB-Port
    („canon_dr:libusb:001:007“). Nach Umstecken oder Neustart ändert sich der Name. Fehlt ein
    so benanntes Gerät, aber am selben Agent gibt es genau ein noch nicht zugeordnetes Gerät
    gleichen Backends und Modells, wird der Scanner automatisch darauf umgestellt."""
    present = {d.get("name") for d in devices}
    scanners = s.scalars(select(Scanner).where(Scanner.agent_id == node_id)).all()
    used = {sc.device for sc in scanners}
    changed = False
    for sc in scanners:
        if sc.device in present or "libusb" not in sc.device:
            continue
        cands = [d for d in devices if d.get("name") not in used and _backend(d.get("name", "")) == _backend(sc.device)
                 and (d.get("model") or "") == (sc.model or "") and (d.get("vendor") or "") == (sc.vendor or "")]
        if len(cands) == 1:
            old = sc.device
            sc.device = cands[0]["name"]
            used.add(sc.device)
            changed = True
            bus.publish("button", {"agent": node_id, "device": sc.device, "button": "-", "function": None,
                                   "action": f"„{sc.name}“ neu zugeordnet ({old} → {sc.device})",
                                   "scanner_id": sc.id, "at": utcnow().isoformat()})
    if changed:
        db.bump_config_version(s)
    return changed


@router.get("/config")
def agent_config(node_id: str = Depends(require_node), s: Session = Depends(db.get_session)):
    """Konfiguration für den Offline-Betrieb: Tastenbelegung + Scan-Parameter."""
    scanners = s.scalars(select(Scanner).where(Scanner.agent_id == node_id, Scanner.enabled.is_(True))).all()
    profiles = {p.id: p for p in s.scalars(select(Profile))}
    out = []
    for sc in scanners:
        used = {b.get("profile_id") for b in sc.buttons or []}
        if (sc.paper_trigger or {}).get("profile_id"):
            used.add(sc.paper_trigger["profile_id"])
        out.append({
            "id": sc.id, "name": sc.name, "device": sc.device, "buttons": sc.buttons or [],
            "paper_trigger": sc.paper_trigger or {},
            "profiles": {str(pid): {"name": profiles[pid].name, "scan": scan_params(profiles[pid], sc)["scan"]}
                         for pid in used if pid in profiles},
        })
    return {"config_version": db.config_version(s), "scanners": out}


class OptionsIn(BaseModel):
    device: str
    options: list[dict]
    error: str | None = None


@router.post("/options")
def device_options(body: OptionsIn, node_id: str = Depends(require_node), s: Session = Depends(db.get_session)):
    n = _agent(s, node_id)
    info = dict(n.info or {})
    opts = dict(info.get("options", {}))
    opts[body.device] = {"options": body.options, "error": body.error, "at": utcnow().isoformat()}
    info["options"] = opts
    n.info = info
    s.commit()
    bus.publish("options", {"agent": node_id, "device": body.device})
    return {"ok": True}


class ButtonIn(BaseModel):
    device: str
    button: str
    function: int | None = None
    job_id: str | None = None


def _mapping(sc: Scanner, button: str, function: int | None):
    exact = [b for b in sc.buttons or [] if b.get("button") == button and b.get("function") not in (None, "")
             and int(b["function"]) == (function if function is not None else -999)]
    if exact:
        return exact[0]
    anyf = [b for b in sc.buttons or [] if b.get("button") == button and b.get("function") in (None, "")]
    return anyf[0] if anyf else None


# Letzter Tastendruck je Scanner (für /api/v1 – z. B. eine freie Taste als Auslöser im Smart Home)
LAST_BUTTON: dict[int, dict] = {}


def _remember(event: dict, action: str, job_id: str | None = None):
    if event.get("scanner_id"):
        LAST_BUTTON[event["scanner_id"]] = {"button": event["button"], "function": event["function"], "at": event["at"] + "Z",
                                            "action": action, "job_id": job_id}


@router.post("/button")
def button(body: ButtonIn, node_id: str = Depends(require_node), s: Session = Depends(db.get_session)):
    sc = s.scalars(select(Scanner).where(Scanner.agent_id == node_id, Scanner.device == body.device)).first()
    event = {"agent": node_id, "device": body.device, "button": body.button, "function": body.function,
             "scanner_id": sc.id if sc else None, "at": utcnow().isoformat()}
    if not sc or not sc.enabled:
        bus.publish("button", {**event, "action": "Scanner nicht eingerichtet"})
        return {"job": None}
    m = _mapping(sc, body.button, body.function)
    profile = s.get(Profile, m["profile_id"]) if m else None
    if not profile:
        bus.publish("button", {**event, "action": "keine Belegung"})
        _remember(event, "keine Belegung")
        return {"job": None}
    existing = s.get(Job, body.job_id) if body.job_id else None
    job = existing or create_job(s, sc, profile, source="button",
                                 trigger={"button": body.button, "function": body.function},
                                 job_id=body.job_id, state="scanning")
    bus.publish("button", {**event, "action": f"Scan mit „{profile.name}“", "job_id": job.id})
    _remember(event, f"Scan mit „{profile.name}“", job.id)
    return {"job": agent_job_payload(job, sc, profile)}


class OfflineJobIn(BaseModel):
    job_id: str
    device: str
    profile_id: int
    source: str = "button-offline"
    trigger: dict = {}
    created_at: datetime | None = None


@router.post("/jobs")
def create_offline_job(body: OfflineJobIn, node_id: str = Depends(require_node), s: Session = Depends(db.get_session)):
    """Idempotent: Agent meldet einen Scan, der ohne Controller-Verbindung entstanden ist."""
    job = s.get(Job, body.job_id)
    if job:
        return {"ok": True, "existing": True}
    sc = s.scalars(select(Scanner).where(Scanner.agent_id == node_id, Scanner.device == body.device)).first()
    profile = s.get(Profile, body.profile_id)
    if not sc or not profile:
        raise HTTPException(404, "Scanner oder Profil unbekannt")
    create_job(s, sc, profile, source=body.source, trigger=body.trigger, job_id=body.job_id, state="uploading",
               created_at=body.created_at)
    return {"ok": True, "existing": False}


class StateIn(BaseModel):
    state: str
    message: str = ""
    pages: int | None = None
    level: str = "info"
    scan_info: dict | None = None


@router.post("/jobs/{job_id}/state")
def job_state(job_id: str, body: StateIn, node_id: str = Depends(require_node), s: Session = Depends(db.get_session)):
    job = s.get(Job, job_id)
    if not job:
        raise HTTPException(404)
    if job.state == "cancelled":
        return {"cancelled": True}
    if body.state not in ("scanning", "uploading", "failed", "cancelled"):
        raise HTTPException(400, "Ungültiger Status")
    if body.pages is not None:
        job.page_count = body.pages
    if body.scan_info:
        job.scan_info = {**(job.scan_info or {}), **body.scan_info}
    pct = None
    if body.state == "scanning" and not body.message and body.pages is None and not body.scan_info:
        return {"cancelled": False}  # reine Abfrage, ob abgebrochen wurde
    update_job(s, job, state=body.state, step=body.state, percent=pct, message=body.message or None,
               level=body.level,
               error=body.message if body.state == "failed" else None)
    return {"cancelled": False}


@router.post("/jobs/{job_id}/pages")
def upload_page(job_id: str, index: int = Form(...), side: str = Form("front"), sheet: int = Form(0),
                file: UploadFile = File(...), node_id: str = Depends(require_node),
                s: Session = Depends(db.get_session)):
    job = s.get(Job, job_id)
    if not job:
        raise HTTPException(404)
    if job.state == "cancelled":
        raise HTTPException(409, "Job abgebrochen")
    ext = {"image/png": ".png", "image/tiff": ".tif", "image/jpeg": ".jpg"}.get(file.content_type or "", ".png")
    raw = os.path.join(job_dir(job_id), "raw")
    os.makedirs(raw, exist_ok=True)
    fname = f"page_{index:04d}{ext}"
    with open(os.path.join(raw, fname), "wb") as fh:
        while chunk := file.file.read(1024 * 1024):
            fh.write(chunk)
    page = s.scalars(select(Page).where(Page.job_id == job_id, Page.index == index)).first()
    if not page:
        page = Page(job_id=job_id, index=index)
        s.add(page)
    page.side, page.sheet, page.filename, page.content_type = side, sheet, fname, file.content_type or "image/png"
    job.page_count = max(job.page_count, index)
    s.commit()
    return {"ok": True}


class ScannedIn(BaseModel):
    pages: int
    scan_info: dict = {}


@router.post("/jobs/{job_id}/scanned")
def scanned(job_id: str, body: ScannedIn, node_id: str = Depends(require_node), s: Session = Depends(db.get_session)):
    job = s.get(Job, job_id)
    if not job:
        raise HTTPException(404)
    if job.state in FINAL_STATES:
        return {"ok": True}
    have = len(job.pages)
    if have < body.pages:
        raise HTTPException(409, f"Erst {have} von {body.pages} Seiten hochgeladen")
    job.page_count = body.pages
    job.scan_info = {**(job.scan_info or {}), **body.scan_info}
    if body.pages == 0:
        update_job(s, job, state="failed", error="Keine Seiten gescannt (Einzug leer?)",
                   message="Keine Seiten gescannt", level="error")
        return {"ok": True}
    update_job(s, job, state="queued", step="queued", percent=0,
               message=f"{body.pages} Seiten gescannt – wartet auf Verarbeitung")
    return {"ok": True}

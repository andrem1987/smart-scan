"""Öffentliche Lese-API für Smart Home und Skripte (openHAB, Home Assistant, curl …).

Anmeldung mit einem API-Schlüssel (Konto → API-Schlüssel):
  ``Authorization: Bearer ssk_…``  oder  ``X-API-Key: ssk_…``
Ein Schlüssel hat die Rechte seines Benutzers, kann aber nur lesen und gilt nur für /api/v1.
Die Felder hier sind bewusst flach und stabil – siehe docs/api.md.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from smartscan_common import VERSION

from . import db
from .api_agent import LAST_BUTTON
from .db import Job, Node, Scanner
from .services import ACTIVE_STATES, agent_label, node_online, scanner_status
from .users import Viewer, api_viewer

router = APIRouter(prefix="/api/v1", tags=["api-v1"])


def _hidden_agent(s: Session) -> str | None:
    from . import simulator
    return simulator.NODE_ID if simulator.hidden(s) else None


def _iso(dt):
    return dt.isoformat() + "Z" if dt else None


def _job_out(j: Job) -> dict:
    return {"id": j.id, "short": j.id[:8], "state": j.state, "step": j.step, "percent": j.percent,
            "message": j.message, "error": j.error or None, "scanner_id": j.scanner_id, "scanner": j.scanner_name,
            "profile": j.profile_name, "source": j.source, "pages": j.page_count, "pages_kept": j.pages_kept,
            "documents": len(j.documents or []), "created_at": _iso(j.created_at), "finished_at": _iso(j.finished_at)}


def _visible_jobs(s: Session, viewer: Viewer):
    from .api_ui import job_filter
    return job_filter(select(Job).order_by(Job.created_at.desc()), viewer)


def _scanner_out(s: Session, sc: Scanner, agents: dict[str, Node], viewer: Viewer) -> dict:
    agent = agents.get(sc.agent_id)
    st = scanner_status(sc, agent, agents)
    raw = (((agent.info or {}).get("states") or {}).get(sc.device) or {}) if agent else {}
    state = st["state"]
    jobs = _visible_jobs(s, viewer).where(Job.scanner_id == sc.id)
    current = s.scalars(jobs.where(Job.state.in_(ACTIVE_STATES + ("review",)))).first()
    last = s.scalars(jobs.where(Job.state.not_in(ACTIVE_STATES))).first()
    return {
        "id": sc.id, "name": sc.name, "model": f"{sc.vendor} {sc.model}".strip(), "enabled": sc.enabled,
        "agent": agent_label(agent) if agent else sc.agent_id, "agent_online": node_online(agent),
        # Zustand: ready | standby | busy | off | error | checking | unknown | moved
        "state": state, "label": st["label"],
        "online": state in ("ready", "standby", "busy", "error"),     # Scanner eingeschaltet und erreichbar
        "power": st["power"] is True, "standby": state == "standby", "busy": state == "busy",
        "paper": bool(raw.get("paper")) if state in ("ready", "standby", "busy") else False,
        "error": raw.get("error") if state == "error" else None,
        "function": raw.get("function"),                               # Funktionsnummer im Scanner-Display
        "last_button": LAST_BUTTON.get(sc.id),
        "current_job": _job_out(current) if current else None,
        "last_job": _job_out(last) if last else None,
    }


def _scanners(s: Session, viewer: Viewer) -> tuple[list[Scanner], dict[str, Node]]:
    hide = _hidden_agent(s)
    agents = {n.id: n for n in s.scalars(select(Node).where(Node.kind == "agent")) if n.id != hide}
    scanners = [sc for sc in s.scalars(select(Scanner).order_by(Scanner.name))
                if sc.agent_id != hide and viewer.can_use_scanner(sc.id)]
    return scanners, agents


@router.get("/status")
def status(viewer: Viewer = Depends(api_viewer), s: Session = Depends(db.get_session)):
    """Kurzüberblick: Version, Scanner, Agents, Processoren, Warteschlange."""
    scanners, agents = _scanners(s, viewer)
    outs = [_scanner_out(s, sc, agents, viewer) for sc in scanners]
    workers = [n for n in s.scalars(select(Node).where(Node.kind == "worker"))]
    counts = dict(s.execute(select(Job.state, func.count()).where(Job.state.in_(ACTIVE_STATES))
                            .group_by(Job.state)).all())
    return {"version": VERSION, "user": viewer.username,
            "scanners": {"total": len(outs), "online": sum(o["online"] for o in outs),
                         "busy": sum(o["busy"] for o in outs), "standby": sum(o["standby"] for o in outs)},
            "agents": {"total": len(agents), "online": sum(node_online(a) for a in agents.values())},
            "processors": {"total": len(workers), "online": sum(node_online(w) for w in workers)},
            "jobs": {"active": sum(counts.values()), "queued": counts.get("queued", 0),
                     "processing": counts.get("processing", 0),
                     "review": s.scalar(select(func.count()).select_from(Job).where(Job.state == "review")) or 0}}


@router.get("/scanners")
def scanners(viewer: Viewer = Depends(api_viewer), s: Session = Depends(db.get_session)):
    scs, agents = _scanners(s, viewer)
    return [_scanner_out(s, sc, agents, viewer) for sc in scs]


@router.get("/scanners/{ref}")
def scanner(ref: str, viewer: Viewer = Depends(api_viewer), s: Session = Depends(db.get_session)):
    """Ein Scanner – über seine Nummer (z. B. 1) oder seinen Namen (Groß-/Kleinschreibung egal)."""
    scs, agents = _scanners(s, viewer)
    sc = next((x for x in scs if str(x.id) == ref), None) or next((x for x in scs if x.name.lower() == ref.lower()), None)
    if not sc:
        raise HTTPException(404, "Scanner nicht gefunden")
    return _scanner_out(s, sc, agents, viewer)


@router.get("/jobs")
def jobs(limit: int = Query(10, ge=1, le=100), scanner_id: int | None = None, state: str | None = None,
         viewer: Viewer = Depends(api_viewer), s: Session = Depends(db.get_session)):
    q = _visible_jobs(s, viewer)
    if scanner_id is not None:
        q = q.where(Job.scanner_id == scanner_id)
    if state:
        q = q.where(Job.state.in_([x.strip() for x in state.split(",") if x.strip()]))
    return [_job_out(j) for j in s.scalars(q.limit(limit))]


@router.get("/jobs/{job_id}")
def job(job_id: str, viewer: Viewer = Depends(api_viewer), s: Session = Depends(db.get_session)):
    j = s.get(Job, job_id)
    if not j and len(job_id) >= 6:   # Kurzform (erste Zeichen der ID)
        j = s.scalars(select(Job).where(Job.id.like(f"{job_id}%"))).first()
    if not j or not viewer.can_see_job(j.user_id, j.scanner_id):
        raise HTTPException(404, "Job nicht gefunden")
    return _job_out(j)

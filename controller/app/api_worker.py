"""API für Processor-Worker (Leerseiten, OCR, Ablage)."""
from __future__ import annotations

import json
import os
import threading

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import db
from .db import Job, Node, Page, Scanner, Target, utcnow
from .security import require_node, reveal_target_config
from .services import agent_label, job_dir, update_job

router = APIRouter(prefix="/api/worker", tags=["worker"])
_claim_lock = threading.Lock()


class HeartbeatIn(BaseModel):
    name: str
    version: str = ""
    slots: int = 1
    busy: bool = False


def _touch(s: Session, node_id: str, body: HeartbeatIn):
    n = s.get(Node, node_id) or Node(id=node_id, kind="worker", name=body.name)
    n.name, n.version, n.last_seen = body.name, body.version, utcnow()
    n.info = {**(n.info or {}), "slots": body.slots, "busy": body.busy}
    s.merge(n)
    s.commit()


@router.post("/heartbeat")
def heartbeat(body: HeartbeatIn, node_id: str = Depends(require_node), s: Session = Depends(db.get_session)):
    _touch(s, node_id, body)
    return {"ok": True}


@router.post("/claim")
def claim(body: HeartbeatIn, node_id: str = Depends(require_node), s: Session = Depends(db.get_session)):
    _touch(s, node_id, body)
    with _claim_lock:
        job = s.scalars(select(Job).where(Job.state == "queued").order_by(Job.created_at)).first()
        if not job:
            return Response(status_code=204)
        job.worker = body.name
        update_job(s, job, state="processing", step="download", percent=0,
                   message=f"Verarbeitung durch Worker „{body.name}“ gestartet")
    targets = []
    for t in job.settings.get("output", {}).get("targets", []):
        tgt = s.get(Target, t.get("target_id"))
        if tgt:
            targets.append({"id": tgt.id, "name": tgt.name, "type": tgt.type, "path": t.get("path", ""),
                            "config": reveal_target_config(tgt.type, tgt.config)})
    sc = s.get(Scanner, job.scanner_id) if job.scanner_id else None
    meta = {"source": job.source, "button": (job.trigger or {}).get("button") or "",
            "function": (job.trigger or {}).get("function"), "seq": (job.trigger or {}).get("seq") or 0,
            "agent": agent_label(s.get(Node, sc.agent_id)) if sc else ""}
    return {"job": {
        "id": job.id, "created_at": job.created_at.isoformat(), "scanner_name": job.scanner_name, "meta": meta,
        "profile_name": job.profile_name, "settings": job.settings,
        "dpi": job.settings.get("scan", {}).get("resolution", 300),
        "pages": [{"index": p.index, "side": p.side, "sheet": p.sheet, "override": p.override} for p in job.pages],
        "targets": targets,
    }}


def _job(s: Session, job_id: str) -> Job:
    job = s.get(Job, job_id)
    if not job:
        raise HTTPException(404)
    return job


@router.get("/jobs/{job_id}/pages/{index}")
def page_file(job_id: str, index: int, node_id: str = Depends(require_node), s: Session = Depends(db.get_session)):
    p = s.scalars(select(Page).where(Page.job_id == job_id, Page.index == index)).first()
    if not p:
        raise HTTPException(404)
    path = os.path.join(job_dir(job_id), "raw", p.filename)
    if not os.path.exists(path):
        raise HTTPException(410, "Rohdaten wurden bereits gelöscht")
    return FileResponse(path, media_type=p.content_type)


class ProgressIn(BaseModel):
    step: str
    percent: float = 0
    message: str = ""
    level: str = "info"


@router.post("/jobs/{job_id}/progress")
def progress(job_id: str, body: ProgressIn, node_id: str = Depends(require_node),
             s: Session = Depends(db.get_session)):
    job = _job(s, job_id)
    if job.state == "cancelled":
        raise HTTPException(409, "Job abgebrochen")
    state = "delivering" if body.step == "delivery" else "processing"
    update_job(s, job, state=state, step=body.step, percent=body.percent,
               message=body.message if body.message else None, level=body.level)
    return {"ok": True}


@router.post("/jobs/{job_id}/analysis")
async def analysis(job_id: str, request: Request, node_id: str = Depends(require_node)):
    form = await request.form()
    meta = json.loads(form["analysis"])
    d = os.path.join(job_dir(job_id), "preview")
    os.makedirs(d, exist_ok=True)
    for key, val in form.multi_items():
        if key.startswith(("thumb_", "overlay_")) and hasattr(val, "read"):
            data = await val.read()
            if data:
                with open(os.path.join(d, f"{key}.jpg"), "wb") as fh:
                    fh.write(data)
    s = db.SessionLocal()
    try:
        job = _job(s, job_id)
        by_index = {e["index"]: e for e in meta.get("pages", [])}
        for p in job.pages:
            if p.index in by_index:
                p.analysis = by_index[p.index]
        job.analysis = {k: v for k, v in meta.items() if k != "pages"}
        job.pages_kept = sum(1 for e in meta.get("pages", []) if e.get("keep"))
        s.commit()
    finally:
        s.close()
    return {"ok": True}


@router.post("/jobs/{job_id}/documents")
async def documents(job_id: str, request: Request, node_id: str = Depends(require_node)):
    """Alle erzeugten Dateien (PDF, TIFF, Einzelseiten, TXT, ZIP) für Download/Archiv speichern."""
    form = await request.form()
    docs = json.loads(form["documents"])
    d = os.path.join(job_dir(job_id), "documents")
    os.makedirs(d, exist_ok=True)
    for f in os.listdir(d):
        os.remove(os.path.join(d, f))
    used = set()
    for doc in docs:
        for f in doc.get("files", []):
            up = form.get(f.pop("key", ""))
            if up is None:
                continue
            stored = os.path.basename(f["name"]).replace("/", "_") or "datei"
            stem, ext = os.path.splitext(stored)
            i = 2
            while stored in used:
                stored = f"{stem}_{i}{ext}"
                i += 1
            used.add(stored)
            with open(os.path.join(d, stored), "wb") as fh:
                while chunk := await up.read(1024 * 1024):
                    fh.write(chunk)
            f["stored"] = stored
            f["size"] = os.path.getsize(os.path.join(d, stored))
        pdf = next((f for f in doc.get("files", []) if f.get("format") == "pdf"), None)
        doc["size"] = (pdf or (doc.get("files") or [{}])[0]).get("size", 0)
    s = db.SessionLocal()
    try:
        job = _job(s, job_id)
        job.documents = docs
        s.commit()
    finally:
        s.close()
    return {"ok": True}


class CompleteIn(BaseModel):
    deliveries: list[dict] = []
    documents: int = 0
    pages_kept: int = 0
    duration_s: float = 0


@router.post("/jobs/{job_id}/complete")
def complete(job_id: str, body: CompleteIn, node_id: str = Depends(require_node),
             s: Session = Depends(db.get_session)):
    job = _job(s, job_id)
    job.deliveries = body.deliveries
    failed = [d for d in body.deliveries if not d.get("ok")]
    if not body.deliveries:
        state, msg = "done", "Fertig (kein Speicherziel konfiguriert – PDF nur im Webinterface)"
    elif failed and len(failed) == len(body.deliveries):
        state, msg = "failed", "Ablage in allen Zielen fehlgeschlagen"
    elif failed:
        state, msg = "partial", f"Teilweise abgelegt – {len(failed)} Ziel(e) fehlgeschlagen"
    else:
        state, msg = "done", f"Fertig: {body.documents} Dokument(e), {body.pages_kept} Seiten in {body.duration_s:.0f}s"
    update_job(s, job, state=state, step="done", percent=100, message=msg,
               error="; ".join(f"{d['target']}: {d.get('error')}" for d in failed) if failed else "",
               level="error" if failed else "info")
    return {"ok": True}


class FailIn(BaseModel):
    error: str


@router.post("/jobs/{job_id}/fail")
def fail(job_id: str, body: FailIn, node_id: str = Depends(require_node), s: Session = Depends(db.get_session)):
    job = _job(s, job_id)
    update_job(s, job, state="failed", error=body.error, message=f"Fehler: {body.error}", level="error")
    return {"ok": True}

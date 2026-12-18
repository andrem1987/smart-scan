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
from .db import Job, Node, Page, Scanner, utcnow
from . import benchmark, delivery, nodelog
from .security import require_node
from .services import agent_label, integration_vars, higher_priority_free, job_dir, running_per_worker, update_job

router = APIRouter(prefix="/api/worker", tags=["worker"])
_claim_lock = threading.Lock()


class HeartbeatIn(BaseModel):
    name: str
    version: str = ""
    slots: int = 1
    busy: bool = False
    ocr_jobs: int | None = None
    features: list[str] | None = None


def _touch(s: Session, node_id: str, body: HeartbeatIn):
    n = s.get(Node, node_id) or Node(id=node_id, kind="worker", name=body.name)
    n.name, n.version, n.last_seen = body.name, body.version, utcnow()
    n.info = {**(n.info or {}), "slots": body.slots, "busy": body.busy}
    if body.ocr_jobs is not None:
        n.info["ocr_jobs"] = body.ocr_jobs
    if body.features is not None:
        n.info["features"] = body.features[:20]
    s.merge(n)
    s.commit()


@router.post("/heartbeat")
def heartbeat(body: HeartbeatIn, node_id: str = Depends(require_node), s: Session = Depends(db.get_session)):
    _touch(s, node_id, body)
    return {"ok": True}


class LogIn(BaseModel):
    lines: list[dict]


@router.post("/log")
def post_log(body: LogIn, node_id: str = Depends(require_node)):
    nodelog.append(node_id, body.lines)
    return {"ok": True}


class SysinfoIn(BaseModel):
    sysinfo: dict


def seen_ip(request: Request) -> str:
    """Adresse, von der die Anfrage kommt – hinter einem Reverse-Proxy die erste aus X-Forwarded-For."""
    fwd = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    return fwd or (request.client.host if request.client else "")


@router.post("/sysinfo")
def post_sysinfo(body: SysinfoIn, request: Request, node_id: str = Depends(require_node),
                 s: Session = Depends(db.get_session)):
    """Systeminfos von Agent und Processor (minütlich) – für System → Detailfenster."""
    n = s.get(Node, node_id)
    if not n:
        return {"ok": False}   # Node meldet sich gleich per poll/claim an; nächster Bericht kommt in 60 s
    if len(json.dumps(body.sysinfo, default=str)) > 32_000:
        raise HTTPException(413, "Systeminfos zu groß")
    n.info = {**(n.info or {}), "sys": body.sysinfo, "ip_seen": seen_ip(request), "sys_at": utcnow().isoformat()}
    s.commit()
    return {"ok": True}


@router.post("/claim")
def claim(body: HeartbeatIn, node_id: str = Depends(require_node), s: Session = Depends(db.get_session)):
    _touch(s, node_id, body)
    with _claim_lock:
        job = s.scalars(select(Job).where(Job.state == "queued").order_by(Job.created_at)).first()
        if job and higher_priority_free(s, node_id, job):
            job = None   # ein höher priorisierter Processor ist frei und holt ihn gleich
        if not job:
            # Kein echter Job: ggf. Performance-Test (nur wenn der Processor gerade nichts verarbeitet)
            task = benchmark.task_for(node_id, running_per_worker(s).get(body.name, 0))
            if task:
                return {"benchmark": task}
            return Response(status_code=204)
        job.worker = body.name
        update_job(s, job, state="processing", step="download", percent=0,
                   message=f"Verarbeitung durch Worker „{body.name}“ gestartet")
    # Speicherziele nur mit Unterordner-Vorlage (für den Pfad mit erster Textzeile) – keine
    # Zugangsdaten: die Ablage übernimmt der Controller selbst
    targets = [{"id": int(t.get("target_id") or 0), "path": t.get("path", "")}
               for t in job.settings.get("output", {}).get("targets", [])]
    sc = s.get(Scanner, job.scanner_id) if job.scanner_id else None
    meta = {"source": job.source, "button": (job.trigger or {}).get("button") or "",
            "function": (job.trigger or {}).get("function"), "seq": (job.trigger or {}).get("seq") or 0,
            "agent": agent_label(s.get(Node, sc.agent_id)) if sc else "",
            "vars": integration_vars(job)}
    return {"job": {
        "id": job.id, "created_at": job.created_at.isoformat(), "scanner_name": job.scanner_name, "meta": meta,
        "profile_name": job.profile_name, "settings": job.settings,
        "dpi": job.settings.get("scan", {}).get("resolution", 300),
        "pages": [{"index": p.index, "side": p.side, "sheet": p.sheet, "override": p.override,
                   "rotate": p.rotate or 0, "position": p.position, "split_before": p.split_before} for p in job.pages],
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
    update_job(s, job, state="processing", step=body.step, percent=body.percent,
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
    deliveries: list[dict] = []   # veraltet (Processor < 0.2 hat selbst abgelegt) – wird ignoriert
    documents: int = 0
    pages_kept: int = 0
    duration_s: float = 0


@router.post("/jobs/{job_id}/complete")
def complete(job_id: str, body: CompleteIn, node_id: str = Depends(require_node),
             s: Session = Depends(db.get_session)):
    """Processor ist fertig: Dateien liegen auf dem Controller – jetzt legt der Controller ab."""
    job = _job(s, job_id)
    if job.state == "cancelled":
        return {"ok": True}
    if body.pages_kept:
        job.pages_kept = body.pages_kept
    job.deliveries = []
    msg = f"Verarbeitung fertig: {body.documents} Dokument(e) in {body.duration_s:.0f}s"
    has_sink = (job.settings or {}).get("output", {}).get("targets") or (job.trigger or {}).get("integration")
    trig = dict(job.trigger or {})
    if (job.settings or {}).get("output", {}).get("review") and job.documents and not trig.get("review_ok"):
        # Prüfen vor dem Ablegen: Job wartet, bis jemand die Seiten ansieht und freigibt
        trig["layout_dirty"] = False
        job.trigger = trig
        update_job(s, job, state="review", step="review", percent=100,
                   message=msg + " – bitte prüfen und freigeben")
        return {"ok": True}
    trig.pop("review_ok", None)
    trig["layout_dirty"] = False
    job.trigger = trig
    if has_sink and job.documents:
        update_job(s, job, state="delivering", step="delivery", percent=0, message=msg + " – Ablage startet")
        delivery.enqueue(job.id)
    else:
        update_job(s, job, state="done", step="done", percent=100,
                   message=msg + " (kein Speicherziel – Dateien nur im Webinterface)")
    return {"ok": True}


class FailIn(BaseModel):
    error: str


@router.post("/jobs/{job_id}/fail")
def fail(job_id: str, body: FailIn, node_id: str = Depends(require_node), s: Session = Depends(db.get_session)):
    job = _job(s, job_id)
    update_job(s, job, state="failed", error=body.error, message=f"Fehler: {body.error}", level="error")
    return {"ok": True}


# ------------------------------------------------------- Performance-Test
class BenchProgressIn(BaseModel):
    percent: float = 0
    message: str = ""


@router.post("/benchmark/{bid}/progress")
def benchmark_progress(bid: str, body: BenchProgressIn, node_id: str = Depends(require_node)):
    return {"cancel": benchmark.progress(bid, node_id, body.percent, body.message)}


@router.post("/benchmark/{bid}/result")
def benchmark_result(bid: str, body: dict, node_id: str = Depends(require_node), s: Session = Depends(db.get_session)):
    benchmark.result(bid, node_id, s, body)
    return {"ok": True}

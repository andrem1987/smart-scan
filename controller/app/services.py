"""Gemeinsame Logik für die API-Router."""
from __future__ import annotations

import os
import shutil
import threading
import time
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select

from . import config, db
from .db import Job, JobEvent, Node, Profile, Scanner, utcnow
from .events import bus

ACTIVE_STATES = ("pending", "scanning", "uploading", "queued", "processing")
FINAL_STATES = ("done", "partial", "failed", "cancelled")

# Befehle an Agents (flüchtig; Agents fragen alle ~2 s nach)
_commands: dict[str, list[dict]] = {}
_cmd_lock = threading.Lock()


def push_command(agent_id: str, cmd: dict):
    with _cmd_lock:
        _commands.setdefault(agent_id, []).append(cmd)


def pop_commands(agent_id: str) -> list[dict]:
    with _cmd_lock:
        return _commands.pop(agent_id, [])


def job_dir(job_id: str) -> str:
    return os.path.join(config.DATA_DIR, "jobs", job_id)


def node_online(node: Node | None) -> bool:
    return bool(node) and (utcnow() - node.last_seen).total_seconds() < config.NODE_OFFLINE_AFTER


def agent_label(agent: Node | None) -> str:
    if not agent:
        return "?"
    return (agent.info or {}).get("label") or agent.name


def moved_to(scanner: Scanner, agents: dict | None) -> dict | None:
    """Ist das Gerät inzwischen an einem anderen (online) Agent angeschlossen?
    Nur bei eindeutigen Gerätenamen (mit Seriennummer), nicht bei libusb:BUS:GERÄT."""
    if not agents or "libusb" in scanner.device:
        return None
    for a in agents.values():
        if a.id != scanner.agent_id and node_online(a) and any(
                d.get("name") == scanner.device for d in (a.info or {}).get("devices", [])):
            return {"agent_id": a.id, "agent_name": agent_label(a)}
    return None


def scanner_status(scanner: Scanner, agent: Node | None, agents: dict | None = None) -> dict:
    """Ein-/Aus-Status des Scanners aus Sicht des Agents."""
    if not agent or not node_online(agent):
        mv = moved_to(scanner, agents)
        if mv:
            return {"state": "moved", "label": f"Jetzt an Agent „{mv['agent_name']}“ angeschlossen", "power": None,
                    "moved_to": mv}
        return {"state": "unknown", "label": f"Unbekannt (Agent „{agent_label(agent)}“ offline)", "power": None}
    devices = {d["name"]: d for d in agent.info.get("devices", [])}
    st = agent.info.get("states", {}).get(scanner.device, {})
    if scanner.device not in devices:
        mv = moved_to(scanner, agents)
        if mv:
            return {"state": "moved", "label": f"Jetzt an Agent „{mv['agent_name']}“ angeschlossen", "power": None,
                    "moved_to": mv}
        return {"state": "off", "label": "Ausgeschaltet / nicht verbunden", "power": False}
    if st.get("busy"):
        return {"state": "busy", "label": "Scannt …", "power": True}
    if st.get("checking"):
        return {"state": "checking", "label": "Verbindung unterbrochen – wird geprüft …", "power": None}
    if st.get("error"):
        return {"state": "error", "label": f"Fehler: {st['error']}", "power": True}
    if st.get("power_save"):
        return {"state": "standby", "label": "Eingeschaltet (Energiesparmodus)", "power": True}
    if st.get("paper"):
        return {"state": "ready", "label": "Eingeschaltet – Papier eingelegt", "power": True}
    return {"state": "ready", "label": "Eingeschaltet und bereit", "power": True}


def job_summary(j: Job) -> dict:
    return {
        "id": j.id, "short": j.id[:8], "scanner_id": j.scanner_id, "profile_id": j.profile_id,
        "scanner_name": j.scanner_name, "profile_name": j.profile_name, "source": j.source, "trigger": j.trigger,
        "state": j.state, "step": j.step, "percent": j.percent, "message": j.message, "error": j.error,
        "page_count": j.page_count, "pages_kept": j.pages_kept, "worker": j.worker,
        "documents": j.documents, "deliveries": j.deliveries,
        "created_at": j.created_at.isoformat(), "updated_at": j.updated_at.isoformat(),
        "finished_at": j.finished_at.isoformat() if j.finished_at else None,
    }


def add_event(s, job: Job, message: str, level: str = "info", step: str | None = None):
    s.add(JobEvent(job_id=job.id, message=message, level=level, step=step or job.step))


def update_job(s, job: Job, *, state=None, step=None, percent=None, message=None, error=None, log=True,
               level="info"):
    if state:
        job.state = state
        if state in FINAL_STATES:
            job.finished_at = utcnow()
    if step is not None:
        job.step = step
    if percent is not None:
        job.percent = percent
    if message is not None:
        job.message = message
        if log and message:
            add_event(s, job, message, level=level, step=step)
    if error is not None:
        job.error = error
    job.updated_at = utcnow()
    s.commit()
    bus.publish("job", job_summary(job))


def scan_params(profile: Profile, scanner: Scanner) -> dict:
    """Scan-Einstellungen des Profils + scannerspezifische Overrides."""
    from .profiles import normalize
    settings = normalize(profile.settings)
    scan = dict(settings["scan"])
    dev_opts = dict(scan.get("device_options") or {})
    dev_opts.update((scanner.overrides or {}).get("device_options") or {})
    scan["device_options"] = dev_opts
    return {"settings": settings, "scan": scan}


def create_job(s, scanner: Scanner, profile: Profile, source: str, trigger: dict | None = None,
               job_id: str | None = None, state: str = "pending", created_at: datetime | None = None) -> Job:
    params = scan_params(profile, scanner)
    # fortlaufende Nummer je Profil ({seq} im Dateinamen)
    from .db import KV
    kv = s.get(KV, f"seq:{profile.id}") or KV(key=f"seq:{profile.id}", value="0")
    kv.value = str(int(kv.value or 0) + 1)
    s.merge(kv)
    trigger = {**(trigger or {}), "seq": int(kv.value)}
    job = Job(id=job_id or str(uuid.uuid4()), scanner_id=scanner.id, profile_id=profile.id,
              scanner_name=scanner.name, profile_name=profile.name, source=source, trigger=trigger,
              settings=params["settings"], state=state, created_at=created_at or utcnow())
    s.add(job)
    s.flush()
    add_event(s, job, f"Job angelegt ({source}) – Profil „{profile.name}“ auf „{scanner.name}“", step="create")
    s.commit()
    os.makedirs(os.path.join(job_dir(job.id), "raw"), exist_ok=True)
    bus.publish("job", job_summary(job))
    return job


def agent_job_payload(job: Job, scanner: Scanner, profile: Profile | None) -> dict:
    scan = dict(job.settings.get("scan", {}))
    if scanner:
        dev = dict(scan.get("device_options") or {})
        dev.update((scanner.overrides or {}).get("device_options") or {})
        scan["device_options"] = dev
    return {"job_id": job.id, "device": scanner.device, "scanner_id": scanner.id,
            "profile_name": job.profile_name, "scan": scan}


# ------------------------------------------------------- Hintergrundpflege
def housekeeping_loop():
    while True:
        try:
            _housekeeping()
        except Exception as exc:  # noqa: BLE001
            print(f"[housekeeping] {exc}", flush=True)
        time.sleep(30)


def _housekeeping():
    s = db.SessionLocal()
    try:
        now = utcnow()
        # Web-Scans, die nie von einem Agent abgeholt wurden
        for j in s.scalars(select(Job).where(Job.state == "pending")):
            if (now - j.created_at).total_seconds() > config.PENDING_SCAN_TIMEOUT:
                update_job(s, j, state="failed", error="Agent hat den Scan nicht übernommen (offline?)",
                           message="Zeitüberschreitung: Agent hat den Scan nicht gestartet", level="error")
        # Abgestürzte Worker → Job wieder einreihen
        limit = now - timedelta(minutes=config.STALE_PROCESSING_MINUTES)
        for j in s.scalars(select(Job).where(Job.state == "processing", Job.updated_at < limit)):
            update_job(s, j, state="queued", step="queued", percent=0,
                       message="Worker antwortet nicht mehr – Job wurde neu eingereiht", level="warning")
        # Aufbewahrung der Rohdaten
        purge_before = now - timedelta(days=config.RETENTION_DAYS)
        for j in s.scalars(select(Job).where(Job.finished_at < purge_before, Job.files_purged.is_(False))):
            raw = os.path.join(job_dir(j.id), "raw")
            shutil.rmtree(raw, ignore_errors=True)
            j.files_purged = True
            add_event(s, j, f"Rohdaten nach {config.RETENTION_DAYS} Tagen gelöscht", step="retention")
        s.commit()
    finally:
        s.close()

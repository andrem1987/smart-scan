"""Ablage der fertigen Dateien in die Speicherziele – läuft im Controller.

Der Processor liefert nur noch die erzeugten Dateien an den Controller. Der Controller legt
sie anschließend selbst in den Speicherzielen ab. Vorteile: Zugangsdaten der Ziele verlassen
den Controller nicht, ein Processor braucht keinen Netzwerkzugriff auf NAS/Cloud, und eine
fehlgeschlagene Ablage lässt sich ohne erneute Verarbeitung wiederholen.

Ablauf je Job (Zustand „delivering“):
  für jedes Ziel des Profils × jedes Dokument: Dateien hochladen, bis zu DELIVERY_RETRIES
  Versuche mit wachsender Pause; bereits erfolgreich abgelegte Dateien werden übersprungen
  (so holt „Erneut ablegen“ nur die Fehlschläge nach). Danach: done / partial / failed.
Nach einem Neustart werden Jobs, die noch in „delivering“ stehen, automatisch fortgesetzt.
"""
from __future__ import annotations

import logging
import os
import queue
import threading
import time
from datetime import timezone

from sqlalchemy import select

from smartscan_common import naming
from smartscan_common import targets as tmod

from . import config, db
from .db import Job, Target
from .security import reveal_target_config
from .services import job_dir, update_job

log = logging.getLogger("smartscan.delivery")

_q: "queue.Queue[str]" = queue.Queue()
_pending: set[str] = set()
_lock = threading.Lock()
_started = False


def enqueue(job_id: str) -> None:
    with _lock:
        if job_id in _pending:
            return
        _pending.add(job_id)
    _q.put(job_id)


def start() -> None:
    """Worker-Threads starten und unterbrochene Ablagen wieder einreihen."""
    global _started
    if _started:
        return
    _started = True
    s = db.SessionLocal()
    try:
        for j in s.scalars(select(Job).where(Job.state == "delivering")):
            update_job(s, j, message="Ablage nach Neustart des Controllers fortgesetzt", level="warning")
            enqueue(j.id)
    finally:
        s.close()
    for i in range(config.DELIVERY_WORKERS):
        threading.Thread(target=_worker, daemon=True, name=f"delivery-{i + 1}").start()


def _worker() -> None:
    while True:
        job_id = _q.get()
        try:
            deliver(job_id)
        except Exception as exc:  # noqa: BLE001
            log.exception("Ablage %s: unerwarteter Fehler", job_id)
            s = db.SessionLocal()
            try:
                j = s.get(Job, job_id)
                if j and j.state == "delivering":
                    update_job(s, j, state="failed", error=str(exc)[:500], message=f"Ablage fehlgeschlagen: {exc}", level="error")
            finally:
                s.close()
        finally:
            with _lock:
                _pending.discard(job_id)


def _folder(job: Job, doc: dict, tid: int, path_tpl: str) -> str:
    """Unterordner: vom Processor vorberechnet (kennt die erste Textzeile), sonst hier rendern."""
    pre = (doc.get("folders") or {}).get(str(tid))
    if pre is not None:
        return pre
    if not path_tpl:
        return ""
    now = job.created_at.replace(tzinfo=timezone.utc).astimezone()
    try:
        return naming.render(path_tpl, now=now, profile=job.profile_name or "", scanner=job.scanner_name or "",
                             job=job.id, pages=int(doc.get("pages") or 0), n=int(doc.get("n") or 1),
                             source=job.source or "", seq=int((job.trigger or {}).get("seq") or 0))
    except ValueError:
        return ""


def deliver(job_id: str) -> None:
    s = db.SessionLocal()
    try:
        job = s.get(Job, job_id)
        if not job or job.state != "delivering":
            return
        docs = job.documents or []
        entries = (job.settings or {}).get("output", {}).get("targets", [])
        doc_dir = os.path.join(job_dir(job.id), "documents")
        previous = [d for d in (job.deliveries or []) if d.get("ok")]
        done_keys = {(d.get("target_id"), d.get("document")) for d in previous}
        results = list(previous)
        total = max(1, len(entries) * max(1, len(docs)))
        step_no = 0
        integ_entry = (job.trigger or {}).get("integration")
        if integ_entry:
            entries = [*entries, {"integration": integ_entry}]
            total = max(1, len(entries) * max(1, len(docs)))
        for entry in entries:
            if entry.get("integration"):
                sink = _integration_sink(s, entry["integration"])
                if isinstance(sink, str):   # Fehlertext
                    for doc in docs:
                        for f in doc.get("files", []):
                            results.append({"target_id": f"i{entry['integration'].get('id')}",
                                            "target": entry["integration"].get("name") or "Integration",
                                            "document": f["name"], "ok": False, "error": sink})
                    step_no += len(docs)
                    continue
                tid, tgt, impl, cfg = sink
            else:
                tid = int(entry.get("target_id") or 0)
                tgt = s.get(Target, tid)
                if not tgt:
                    for doc in docs:
                        for f in doc.get("files", []):
                            results.append({"target_id": tid, "target": f"#{tid}", "document": f["name"], "ok": False,
                                            "error": "Speicherziel wurde gelöscht"})
                    step_no += len(docs)
                    continue
                impl = tmod.get(tgt.type)
                cfg = reveal_target_config(tgt.type, tgt.config)
            for doc in docs:
                s.refresh(job)
                if job.state != "delivering":
                    return   # abgebrochen
                folder = _folder(job, doc, tid, entry.get("path") or "")
                pending = [(os.path.join(doc_dir, f["stored"]), f["name"]) for f in doc.get("files", [])
                           if f.get("stored") and (tid, f["name"]) not in done_keys]
                missing = [f["name"] for f in doc.get("files", []) if not f.get("stored")]
                for name in missing:
                    results.append({"target_id": tid, "target": tgt.name, "document": name, "ok": False,
                                    "error": "Datei fehlt auf dem Controller"})
                if not pending:
                    step_no += 1
                    continue
                update_job(s, job, step="delivery", percent=100 * step_no / total,
                           message=f"{doc.get('filename') or pending[0][1]} → {tgt.name}")
                ok_res, last_bad = [], []
                for attempt in range(config.DELIVERY_RETRIES):
                    try:
                        out = impl.upload_many(cfg, pending, folder)
                    except Exception as exc:  # noqa: BLE001
                        out = [{"file": n, "ok": False, "error": str(exc)[:300]} for _, n in pending]
                    ok_res += [x for x in out if x["ok"]]
                    last_bad = [x for x in out if not x["ok"]]
                    failed = {x["file"] for x in last_bad}
                    pending = [p for p in pending if p[1] in failed]
                    if not pending:
                        break
                    if attempt + 1 < config.DELIVERY_RETRIES:
                        wait = 3 * (attempt + 1)
                        update_job(s, job, message=f"{tgt.name}: Versuch {attempt + 1} fehlgeschlagen – neuer Versuch in {wait} s",
                                   level="warning")
                        time.sleep(wait)
                for x in ok_res + last_bad:
                    results.append({"target_id": tid, "target": tgt.name, "document": x["file"], "ok": x["ok"],
                                    "location": x.get("location"), "error": x.get("error")})
                step_no += 1
                job.deliveries = results
                if last_bad:
                    update_job(s, job, percent=100 * step_no / total, level="error",
                               message=f"✗ {tgt.name}: " + "; ".join(f"{x['file']}: {x.get('error')}" for x in last_bad))
                else:
                    loc = f" ({ok_res[0].get('location')})" if len(ok_res) == 1 and ok_res[0].get("location") else ""
                    update_job(s, job, percent=100 * step_no / total,
                               message=f"✓ {tgt.name}: {len(ok_res)} Datei(en) abgelegt{loc}")
        _finish(s, job, results)
    finally:
        s.close()


class _Named:
    def __init__(self, name):
        self.name = name


class _IntegrationUpload:
    """Integration wie ein Speicherziel benutzen: ein Dokument (PDF bevorzugt) mit den gewählten Werten."""
    RANK = {".pdf": 0, ".tif": 1, ".tiff": 1, ".png": 2, ".jpg": 2, ".jpeg": 2}

    def __init__(self, impl, values):
        self.impl, self.values = impl, values

    def upload_many(self, cfg, files, folder):
        usable = sorted([f for f in files if os.path.splitext(f[1])[1].lower() in self.RANK],
                        key=lambda f: self.RANK[os.path.splitext(f[1])[1].lower()])
        out = [{"file": n, "ok": True, "location": "nicht gesendet (anderes Format verwendet)"}
               for _, n in files if not usable or n != usable[0][1]]
        if usable:
            local, name = usable[0]
            try:
                out.insert(0, {"file": name, "ok": True, "location": self.impl.upload(cfg, local, name, self.values)})
            except Exception as exc:  # noqa: BLE001
                out.insert(0, {"file": name, "ok": False, "error": str(exc)[:300]})
        return out


def _integration_sink(s, entry: dict):
    from . import integrations as ireg
    from .api_integrations import reveal_cfg
    from .db import Integration
    integ = s.get(Integration, int(entry.get("id") or 0))
    if not integ:
        return "Integration wurde gelöscht"
    try:
        impl = ireg.get(integ.type)
    except ireg.IntegrationError as exc:
        return str(exc)
    return (f"i{integ.id}", _Named(integ.name), _IntegrationUpload(impl, entry.get("values") or {}),
            reveal_cfg(impl, integ.config))


def _finish(s, job: Job, results: list[dict]) -> None:
    job.deliveries = results
    failed = [d for d in results if not d.get("ok")]
    n_docs = len(job.documents or [])
    if not results:
        state, msg = "done", "Fertig (kein Speicherziel konfiguriert – Dateien nur im Webinterface)"
    elif failed and len(failed) == len(results):
        state, msg = "failed", "Ablage in allen Zielen fehlgeschlagen"
    elif failed:
        targets = sorted({d["target"] for d in failed})
        state, msg = "partial", f"Teilweise abgelegt – fehlgeschlagen: {', '.join(targets)}"
    else:
        state, msg = "done", f"Fertig: {n_docs} Dokument(e), {job.pages_kept or 0} Seiten abgelegt"
    update_job(s, job, state=state, step="done", percent=100, message=msg,
               error="; ".join(f"{d['target']}: {d.get('error')}" for d in failed)[:2000] if failed else "",
               level="error" if failed else "info")

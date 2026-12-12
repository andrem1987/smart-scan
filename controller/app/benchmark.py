"""Performance-Test der Processoren: Auftrag verteilen, Fortschritt sammeln, Empfehlung berechnen."""
from __future__ import annotations

import copy
import json
import threading
import time
import uuid

from .db import KV

_lock = threading.Lock()
_current: dict | None = None        # laufender bzw. letzter Test
START_TIMEOUT = 15 * 60             # so lange darf ein Processor brauchen, um frei zu werden


def _now() -> float:
    return time.time()


def start(node_ids: list[str], settings: dict, mode: str, profile_name: str) -> dict:
    global _current
    with _lock:
        if _current and _current["state"] == "running":
            raise ValueError("Es läuft bereits ein Performance-Test")
        _current = {
            "id": uuid.uuid4().hex, "state": "running", "mode": mode if mode in ("schnell", "gruendlich") else "schnell",
            "profile_name": profile_name, "settings": settings, "started": _now(), "finished": None,
            "nodes": {nid: {"state": "waiting", "percent": 0, "message": "Wartet, bis der Processor frei ist …",
                            "result": None, "error": "", "started": None, "finished": None} for nid in node_ids},
        }
        return public()


def public() -> dict | None:
    if not _current:
        return None
    out = copy.deepcopy(_current)
    out.pop("settings", None)
    return out


def task_for(node_id: str, running: int) -> dict | None:
    """Beim Claim: Test-Auftrag, wenn für diesen Processor einer wartet und er nichts verarbeitet."""
    with _lock:
        if not _current or _current["state"] != "running":
            return None
        n = _current["nodes"].get(node_id)
        if not n or n["state"] != "waiting":
            return None
        if running:
            n["message"] = f"Wartet, bis der Processor frei ist ({running} Job(s) in Arbeit) …"
            return None
        n.update(state="running", started=_now(), message="Startet …")
        return {"id": _current["id"], "mode": _current["mode"], "settings": copy.deepcopy(_current["settings"])}


def progress(bid: str, node_id: str, percent: float, message: str) -> bool:
    """→ True, wenn abgebrochen werden soll."""
    with _lock:
        if not _current or _current["id"] != bid:
            return True
        n = _current["nodes"].get(node_id)
        if not n:
            return True
        n["percent"], n["message"] = max(0.0, min(100.0, float(percent))), str(message)[:200]
        return _current["state"] == "cancelled"


def result(bid: str, node_id: str, s, payload: dict):
    with _lock:
        if not _current or _current["id"] != bid or node_id not in _current["nodes"]:
            return
        n = _current["nodes"][node_id]
        n["finished"] = _now()
        if payload.get("result"):
            n.update(state="done", percent=100, message="Fertig", result=payload["result"],
                     recommendation=recommend(payload["result"]))
        else:
            n.update(state="cancelled" if payload.get("cancelled") else "failed",
                     error=str(payload.get("error") or "unbekannter Fehler")[:500],
                     message="Abgebrochen" if payload.get("cancelled") else "Fehlgeschlagen")
        _maybe_finish(s)


def cancel(s):
    with _lock:
        if _current and _current["state"] == "running":
            _current["state"] = "cancelled"
            for n in _current["nodes"].values():
                if n["state"] == "waiting":
                    n.update(state="cancelled", message="Abgebrochen")
            _maybe_finish(s, force=True)


def housekeeping(s, workers_online: set[str]):
    """Processoren, die offline gehen oder nie frei werden, nicht ewig warten lassen."""
    with _lock:
        if not _current or _current["state"] not in ("running", "cancelled"):
            return
        for nid, n in _current["nodes"].items():
            if n["state"] in ("waiting", "running") and nid not in workers_online:
                n.update(state="failed", error="Processor ist offline gegangen", message="Offline")
            elif n["state"] == "waiting" and _now() - _current["started"] > START_TIMEOUT:
                n.update(state="failed", error="Processor wurde nicht frei (dauerhaft beschäftigt)", message="Zeitüberschreitung")
        _maybe_finish(s)


def _maybe_finish(s, force=False):
    if not _current:
        return
    if all(n["state"] in ("done", "failed", "cancelled") for n in _current["nodes"].values()):
        if _current["state"] == "running":
            _current["state"] = "done"
        _current["finished"] = _now()
        _current["priority"] = priority(_current)
        s.merge(KV(key="benchmark_last", value=json.dumps(public())))
        s.commit()


def load_last(s):
    """Beim Start: letztes Ergebnis wieder anzeigen."""
    global _current
    kv = s.get(KV, "benchmark_last")
    if kv and kv.value and not _current:
        try:
            _current = json.loads(kv.value)
        except ValueError:
            pass


# ------------------------------------------------------------- Empfehlung
def recommend(res: dict) -> dict:
    """Beste Kombination nach Durchsatz; bei fast gleichem Durchsatz (≤ 5 %) die mit weniger parallelen
    Jobs – braucht weniger Arbeitsspeicher, und ein einzelnes Dokument ist schneller fertig."""
    sc = [x for x in res.get("scenarios", []) if x.get("jobs_per_min")]
    if not sc:
        return {}
    best = max(sc, key=lambda x: x["jobs_per_min"])
    good = [x for x in sc if x["jobs_per_min"] >= best["jobs_per_min"] * 0.95]
    pick = min(good, key=lambda x: (x["concurrency"], x["per_job_s"]))
    single = min((x for x in sc if x["concurrency"] == 1), key=lambda x: x["per_job_s"], default=None)
    reasons = []
    if pick["concurrency"] == 1:
        reasons.append("Mehrere parallele Jobs bringen hier keinen spürbaren Gewinn – ein Job nach dem anderen mit "
                       "allen Kernen für die Texterkennung ist am schnellsten.")
    else:
        base = next((x for x in sc if x["concurrency"] == 1), None)
        gain = (pick["jobs_per_min"] / base["jobs_per_min"] - 1) * 100 if base else 0
        reasons.append(f"{pick['concurrency']} Jobs parallel schaffen {gain:.0f} % mehr Dokumente pro Minute als einer "
                       "nach dem anderen – lohnt sich, wenn mehrere Scans kurz hintereinander kommen.")
        if single and single["per_job_s"] < pick["per_job_s"]:
            reasons.append(f"Ein einzelnes Dokument dauert dabei {pick['per_job_s']:.0f} s statt {single['per_job_s']:.0f} s.")
    if best is not pick:
        reasons.append(f"{best['concurrency']} × {best['ocr_jobs']} ist nur {best['jobs_per_min'] / pick['jobs_per_min'] * 100 - 100:.0f} % "
                       "schneller, braucht aber mehr Arbeitsspeicher.")
    return {"concurrency": pick["concurrency"], "ocr_jobs": pick["ocr_jobs"], "jobs_per_min": pick["jobs_per_min"],
            "per_job_s": pick["per_job_s"], "reasons": reasons}


def priority(cur: dict) -> list[dict]:
    """Empfohlene Reihenfolge: schnellster Processor (Durchsatz mit empfohlener Einstellung) zuerst."""
    rows = []
    for nid, n in cur["nodes"].items():
        rec = n.get("recommendation") or {}
        if n["state"] == "done" and rec:
            rows.append({"id": nid, "jobs_per_min": rec["jobs_per_min"], "per_job_s": rec["per_job_s"]})
    rows.sort(key=lambda r: (-r["jobs_per_min"], r["per_job_s"]))
    return rows

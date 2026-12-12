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
    for n in out.get("nodes", {}).values():   # immer mit aktueller Empfehlungslogik (auch ältere Ergebnisse)
        if n.get("result"):
            n["recommendation"] = recommend(n["result"])
    if out.get("state") != "running":
        out["priority"] = priority(out)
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
def _alone(x: dict) -> float:
    """Dauer für ein einzelnes Dokument (ältere Ergebnisse ohne Messung: Wert unter Last)."""
    return x.get("alone_s") or x["per_job_s"]


def _fmt(v: float, unit: str = "") -> str:
    t = f"{v:.0f}" if unit == "s" and v >= 10 else f"{v:.1f}".replace(".", ",")
    return t + (" s" if unit == "s" else "")


BALANCE_MAX_SLOWER = 0.30   # „Ausgewogen“: ein einzelnes Dokument darf höchstens 30 % länger dauern


def recommend(res: dict) -> dict:
    """Zwei Ziele, die sich widersprechen:
      * ein einzelnes Dokument soll schnell fertig sein → wenige parallele Jobs, viele OCR-Threads je Job,
      * viele Dokumente pro Minute bei mehreren Scans hintereinander → mehrere parallele Jobs, dafür
        weniger Threads je Job (jedes einzelne dauert länger).
    Ergebnis: bis zu drei Varianten – „Einzelne Scans“, „Ausgewogen“ (empfohlen: höchster Durchsatz, bei dem
    ein einzelnes Dokument höchstens 30 % länger dauert) und „Viele Scans am Stück“ (höchster Durchsatz)."""
    sc = [x for x in res.get("scenarios", []) if x.get("jobs_per_min")]
    if not sc:
        return {}
    fast = min(sc, key=lambda x: (_alone(x), -x["jobs_per_min"]))

    def best_tp(cands):
        top = max(cands, key=lambda x: x["jobs_per_min"])
        good = [x for x in cands if x["jobs_per_min"] >= top["jobs_per_min"] * 0.95]   # ≤ 5 %: weniger parallel
        return min(good, key=lambda x: (x["concurrency"], _alone(x)))

    batch = best_tp(sc)
    balanced = best_tp([x for x in sc if _alone(x) <= _alone(fast) * (1 + BALANCE_MAX_SLOWER)])

    def vs_fast(x):
        gain = (x["jobs_per_min"] / fast["jobs_per_min"] - 1) * 100
        slower = (_alone(x) / _alone(fast) - 1) * 100
        return gain, slower

    def opt(key, x, title):
        gain, slower = vs_fast(x)
        o = {"key": key, "title": title, "concurrency": x["concurrency"], "ocr_jobs": x["ocr_jobs"],
             "jobs_per_min": x["jobs_per_min"], "alone_s": _alone(x), "per_job_s": x["per_job_s"]}
        if x is fast:
            o["reasons"] = [f"Ein einzelnes Dokument ist nach {_fmt(_alone(x), 's')} fertig – schneller geht es nicht."]
            if batch is not fast:
                o["reasons"].append(f"Kommen mehrere Scans auf einmal, schafft er {_fmt(x['jobs_per_min'])} Dok./min "
                                    f"(möglich wären bis zu {_fmt(batch['jobs_per_min'])}).")
        else:
            o["reasons"] = [f"{gain:.0f} % mehr Dokumente pro Minute ({_fmt(x['jobs_per_min'])} statt "
                            f"{_fmt(fast['jobs_per_min'])}), weil {x['concurrency']} Dokumente gleichzeitig verarbeitet werden.",
                            f"Ein einzelnes Dokument dauert dafür {_fmt(_alone(x), 's')} statt {_fmt(_alone(fast), 's')} "
                            f"(+{slower:.0f} %), weil jeder Job nur {x['ocr_jobs']} OCR-Thread(s) bekommt."]
        return o

    options, seen = [], set()
    for key, x, title in (("einzeln", fast, "Einzelne Scans"), ("ausgewogen", balanced, "Ausgewogen"),
                          ("stapel", batch, "Viele Scans am Stück")):
        cfg = (x["concurrency"], x["ocr_jobs"])
        if cfg in seen:
            continue
        seen.add(cfg)
        options.append(opt(key, x, title))
    if len(options) == 1:
        options[0]["title"] = "Schnellste Einstellung"
        options[0]["reasons"] = [f"Ein einzelnes Dokument ist nach {_fmt(_alone(fast), 's')} fertig, und auch bei "
                                 f"mehreren Scans hintereinander ist keine Kombination schneller "
                                 f"({_fmt(fast['jobs_per_min'])} Dok./min)."]
    rec = next(o for o in options if (o["concurrency"], o["ocr_jobs"]) == (balanced["concurrency"], balanced["ocr_jobs"]))
    return {**{k: rec[k] for k in ("concurrency", "ocr_jobs", "jobs_per_min", "alone_s", "per_job_s")},
            "recommended": rec["key"], "options": options}


def priority(cur: dict) -> list[dict]:
    """Empfohlene Reihenfolge: der Processor, der ein Dokument (mit empfohlener Einstellung) am schnellsten fertig hat, zuerst."""
    rows = []
    for nid, n in cur["nodes"].items():
        rec = n.get("recommendation") or {}
        if n["state"] == "done" and rec:
            rows.append({"id": nid, "jobs_per_min": rec["jobs_per_min"], "alone_s": rec.get("alone_s") or rec["per_job_s"]})
    # Wer zuerst frei ist, bekommt den nächsten Job – also der, der ein Dokument am schnellsten fertig hat
    rows.sort(key=lambda r: (r["alone_s"], -r["jobs_per_min"]))
    return rows

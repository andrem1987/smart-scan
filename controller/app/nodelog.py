"""Log-Zeilen der Processoren (und künftig Agents), als JSON-Lines je Node unter DATA_DIR/logs."""
from __future__ import annotations

import json
import os
import re
import threading

from . import config

_lock = threading.Lock()


def _path(node_id: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", node_id)[:120] or "node"
    d = os.path.join(config.DATA_DIR, "logs")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, f"{safe}.jsonl")


def append(node_id: str, lines: list[dict]):
    rows = []
    for e in lines[:1000]:
        try:
            row = {"t": float(e.get("t") or 0), "level": str(e.get("level") or "info")[:10],
                   "logger": str(e.get("logger") or "")[:60], "msg": str(e.get("msg") or "")[:8000]}
            if e.get("job"):
                row["job"] = str(e["job"])[:12]
            rows.append(json.dumps(row, ensure_ascii=False))
        except (TypeError, ValueError):
            continue
    if not rows:
        return
    p = _path(node_id)
    with _lock:
        with open(p, "a", encoding="utf-8") as fh:
            fh.write("\n".join(rows) + "\n")
        max_bytes = config.LOG_MAX_MB * 1024 * 1024   # ab hier wird auf die neuere Hälfte gekürzt
        if os.path.getsize(p) > max_bytes:
            with open(p, "rb") as fh:
                fh.seek(-max_bytes // 2, os.SEEK_END)
                data = fh.read()
            data = data[data.find(b"\n") + 1:]
            with open(p, "wb") as fh:
                fh.write(data)


def tail(node_id: str, limit: int = 500) -> list[dict]:
    p = _path(node_id)
    if not os.path.exists(p):
        return []
    with _lock, open(p, "rb") as fh:
        size = fh.seek(0, os.SEEK_END)
        fh.seek(max(0, size - min(size, 300 * max(50, limit))))
        data = fh.read()
    out = []
    for line in data.decode("utf-8", "replace").splitlines()[-limit:]:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def clear(node_id: str):
    with _lock:
        try:
            os.remove(_path(node_id))
        except FileNotFoundError:
            pass


def purge(days: int):
    """Einträge älter als `days` Tage entfernen (läuft stündlich in der Hauskeeping-Schleife)."""
    import time
    d = os.path.join(config.DATA_DIR, "logs")
    if not os.path.isdir(d):
        return
    limit = time.time() - days * 86400
    for fn in os.listdir(d):
        if not fn.endswith(".jsonl"):
            continue
        p = os.path.join(d, fn)
        with _lock:
            with open(p, "rb") as fh:
                lines = fh.read().splitlines(keepends=True)
            keep = []
            for i, line in enumerate(lines):
                try:
                    if json.loads(line).get("t", 0) >= limit:
                        keep = lines[i:]   # Datei ist zeitlich sortiert
                        break
                except ValueError:
                    continue
            if len(keep) == len(lines):
                continue
            if keep:
                with open(p, "wb") as fh:
                    fh.writelines(keep)
            else:
                os.remove(p)

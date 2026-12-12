"""Performance-Test: misst den echten Verarbeitungsablauf mit künstlichen Testseiten.

Getestet werden mehrere Kombinationen aus WORKER_CONCURRENCY (parallele Jobs) und OCR_JOBS
(Threads je Job). Jeder Test-Job läuft durch die komplette Pipeline (Leerseiten, Aufbereitung,
Begradigen, OCR, PDF) – nur Download und Upload werden durch einen Speicher-Client ersetzt, damit
das Netzwerk das Ergebnis nicht verfälscht.
"""
from __future__ import annotations

import io
import logging
import os
import platform
import random
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import cv2
import numpy as np
from PIL import Image

from smartscan_common import VERSION

from .pipeline import Pipeline

log = logging.getLogger("smartscan.benchmark")

WORDS = ("Rechnung Datum Betrag Kunde Nummer Vertrag Leistung Zeitraum Steuer Summe Zahlung Konto Bank "
         "Versicherung Beitrag Jahr Monat Anschrift Straße Postleitzahl Ort Bestellung Lieferung Artikel "
         "Menge Preis Gesamt Netto Brutto Rabatt Hinweis Bitte überweisen Sie den Betrag innerhalb von Tagen "
         "Mit freundlichen Grüßen Sehr geehrte Damen und Herren vielen Dank für Ihren Auftrag").split()


class Cancelled(Exception):
    pass


# --------------------------------------------------------------- Testseiten
def _text_page(seed: int, dpi: int = 300) -> bytes:
    """A4-Seite mit Fließtext, Tabelle und leichter Schräglage (wie ein typischer Brief)."""
    rnd = random.Random(seed)
    w, h = int(210 / 25.4 * dpi), int(307 / 25.4 * dpi)      # A4 + 10 mm Zugabe wie beim Scan
    img = np.full((h, w), 245, np.uint8)
    y, m = int(0.9 * dpi), int(0.8 * dpi)
    font, scale, th = cv2.FONT_HERSHEY_SIMPLEX, dpi / 300 * 0.95, max(1, dpi // 150)
    lh = int(dpi * 0.19)
    cv2.putText(img, "Muster GmbH  -  Musterstrasse 1  -  12345 Musterstadt", (m, y), font, scale * 0.8, 40, th,
                cv2.LINE_AA)
    y += 3 * lh
    cv2.putText(img, f"Rechnung Nr. {rnd.randint(10000, 99999)}", (m, y), font, scale * 1.6, 20, th + 1, cv2.LINE_AA)
    y += 2 * lh
    while y < h - int(1.6 * dpi):
        if rnd.random() < 0.12:
            y += lh   # Absatz
            continue
        line, x = [], 0
        while True:
            wd = rnd.choice(WORDS)
            (tw, _), _ = cv2.getTextSize(wd + " ", font, scale, th)
            if x + tw > w - 2 * m:
                break
            line.append(wd)
            x += tw
        cv2.putText(img, " ".join(line), (m, y), font, scale, 25, th, cv2.LINE_AA)
        y += lh
    # Rauschen und Schräglage (Begradigen arbeitet mit)
    noise = np.random.default_rng(seed).normal(0, 4, img.shape)
    img = np.clip(img.astype(np.float32) + noise, 0, 255).astype(np.uint8)
    rot = cv2.getRotationMatrix2D((w / 2, h / 2), rnd.uniform(-1.2, 1.2), 1.0)
    img = cv2.warpAffine(img, rot, (w, h), borderValue=245)
    buf = io.BytesIO()
    Image.fromarray(img).save(buf, "PNG", dpi=(dpi, dpi))
    return buf.getvalue()


def _blank_page(seed: int, dpi: int = 300) -> bytes:
    """Leere Rückseite mit leichtem Durchscheinen und Staub."""
    w, h = int(210 / 25.4 * dpi), int(307 / 25.4 * dpi)
    rng = np.random.default_rng(seed)
    img = np.clip(rng.normal(243, 3, (h, w)), 0, 255).astype(np.uint8)
    for _ in range(25):
        cv2.circle(img, (int(rng.integers(0, w)), int(rng.integers(0, h))), int(rng.integers(1, 3)), 120, -1)
    buf = io.BytesIO()
    Image.fromarray(img).save(buf, "PNG", dpi=(dpi, dpi))
    return buf.getvalue()


# ---------------------------------------------------------- Speicher-Client
class _Resp:
    def __init__(self, status=200, content=b"", ctype="application/json", data=None):
        self.status_code, self.content, self.headers = status, content, {"content-type": ctype}
        self._data = data if data is not None else {}

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class MemoryClient:
    """Ersetzt den Controller für die Test-Jobs: liefert Seiten aus dem Speicher, verwirft Ergebnisse."""
    offline = False

    def __init__(self, pages: list[bytes], cancel: threading.Event):
        self.pages, self.cancel = pages, cancel
        self.failed: dict[str, str] = {}

    def request(self, method, path, **kw):
        if self.cancel.is_set() and path.endswith("/progress"):
            return _Resp(409)
        if method == "GET" and "/pages/" in path:
            return _Resp(200, self.pages[int(path.rsplit("/", 1)[1]) - 1], "image/png")
        return _Resp(200)

    def post_json(self, path, payload=None, **kw):
        if path.endswith("/fail"):
            self.failed[path.split("/")[-2]] = (payload or {}).get("error", "")
        return {}


# ------------------------------------------------------------------ Ablauf
def system_info() -> dict:
    keys = {}
    try:
        with open("/proc/cpuinfo") as fh:
            for line in fh:
                if ":" in line:
                    k, v = line.split(":", 1)
                    keys.setdefault(k.strip().lower(), v.strip())
    except OSError:
        pass
    # x86: „model name“; Raspberry Pi: „Model“ (z. B. „Raspberry Pi 4 Model B Rev 1.4“) bzw. „Hardware“
    model = keys.get("model name") or (keys.get("model") if not keys.get("model", "").isdigit() else "") \
        or keys.get("hardware") or ""
    mem = 0
    try:
        with open("/proc/meminfo") as fh:
            for line in fh:
                if line.startswith("MemAvailable:"):
                    mem = int(line.split()[1]) // 1024
    except OSError:
        pass
    cpus = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 1)
    return {"cpus": cpus, "cpu_model": model or platform.processor() or platform.machine(),
            "arch": platform.machine(), "mem_available_mb": mem, "version": VERSION}


def scenarios(cpus: int, mem_mb: int, mode: str) -> list[tuple[int, int]]:
    """Kombinationen (parallele Jobs, OCR-Threads je Job) – höchstens so viele Threads wie Kerne."""
    max_c = max(1, min(cpus, 8, (mem_mb // 700) if mem_mb else cpus))   # ~700 MB je parallelem Job
    cs = [1]
    c = 2
    while c <= max_c:
        cs.append(c)
        c *= 2
    if max_c not in cs and mode == "gruendlich":
        cs.append(max_c)
    out = []
    for c in cs:
        out.append((c, max(1, cpus // c)))
    if mode == "gruendlich" and cpus >= 2:
        out.append((1, max(1, cpus // 2)))   # weniger Threads als Kerne: lohnt das Mehr überhaupt?
    return list(dict.fromkeys(out))


def _job(settings: dict, n_pages: int) -> dict:
    pages = []
    for i in range(1, n_pages + 1):
        pages.append({"index": i, "side": "front" if i % 2 else "back", "sheet": (i + 1) // 2, "override": None})
    return {"id": "bench-" + uuid.uuid4().hex[:10], "settings": settings, "dpi": 300, "pages": pages, "targets": [],
            "profile_name": "Performance-Test", "scanner_name": "Test", "meta": {},
            "created_at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat()}


def run(task: dict, work_root: str, report) -> dict:
    """task: {id, settings, mode}. report(percent, message) – wirft Cancelled bei Abbruch."""
    info = system_info()
    mode = task.get("mode") or "schnell"
    rounds = 1 if mode == "schnell" else 2
    scen = scenarios(info["cpus"], info["mem_available_mb"], mode)
    settings = task["settings"]
    settings.setdefault("scan", {})["duplex"] = "auto"
    # Testdokument: 2 Blatt beidseitig gescannt, Rückseite 2 leer (wird erkannt und entfernt)
    pages = [_text_page(1), _text_page(2), _text_page(3), _blank_page(4)]
    cancel = threading.Event()
    # je Thread-Zahl zusätzlich ein Job allein: so lange wartet man auf ein einzelnes Dokument
    alone_js = sorted({j for c, j in scen if c > 1} - {j for c, j in scen if c == 1})
    total_jobs = sum(c * rounds for c, _ in scen) + 1 + len(alone_js)
    done = [0]
    lock = threading.Lock()

    def tick(msg):
        with lock:
            done[0] += 1
            pct = 100 * done[0] / total_jobs
        if not report(pct, msg):
            cancel.set()

    results = []
    plog = logging.getLogger("smartscan.pipeline")
    old_level = plog.level
    plog.setLevel(logging.WARNING)   # die vielen Test-Jobs nicht einzeln ins Log schreiben
    try:
        # Aufwärmen (Tesseract-Modelle laden, Caches) – zählt nicht
        report(0, "Aufwärmen …")
        client = MemoryClient(pages, cancel)
        Pipeline(client, _job(settings, len(pages)), work_root, info["cpus"]).run()
        if client.failed:
            raise RuntimeError("Test-Job fehlgeschlagen: " + next(iter(client.failed.values())))
        tick("Aufwärmen fertig")
        for c, j in scen:
            if cancel.is_set():
                raise Cancelled()
            n = c * rounds
            report(100 * done[0] / total_jobs, f"Teste {c} parallele Job(s) × {j} OCR-Thread(s) …")
            client = MemoryClient(pages, cancel)
            durations = []

            def one(_):
                t = time.perf_counter()
                Pipeline(client, _job(settings, len(pages)), work_root, j).run()
                durations.append(time.perf_counter() - t)
                tick(f"{c} × {j}: {len(durations)}/{n} Test-Jobs")

            t0 = time.perf_counter()
            with ThreadPoolExecutor(max_workers=c) as ex:
                list(ex.map(one, range(n)))
            wall = time.perf_counter() - t0
            if cancel.is_set():
                raise Cancelled()
            if client.failed:
                raise RuntimeError("Test-Job fehlgeschlagen: " + next(iter(client.failed.values())))
            results.append({"concurrency": c, "ocr_jobs": j, "jobs": n, "seconds": round(wall, 1),
                            "alone_s": round(sum(durations) / len(durations), 1) if c == 1 else None,
                            "per_job_s": round(sum(durations) / len(durations), 1),
                            "jobs_per_min": round(60 * n / wall, 2), "pages_per_min": round(60 * n * 3 / wall, 1)})
            log.info("Performance-Test %d×%d: %.2f Jobs/min, %.1f s je Job", c, j, results[-1]["jobs_per_min"],
                     results[-1]["per_job_s"])
        # Ein Dokument allein mit j OCR-Threads (bei parallelen Kombinationen der Normalfall im Alltag)
        alone = {r["ocr_jobs"]: r["alone_s"] for r in results if r["concurrency"] == 1}
        for j in alone_js:
            if cancel.is_set():
                raise Cancelled()
            report(100 * done[0] / total_jobs, f"Einzelnes Dokument mit {j} OCR-Thread(s) …")
            client = MemoryClient(pages, cancel)
            t = time.perf_counter()
            Pipeline(client, _job(settings, len(pages)), work_root, j).run()
            alone[j] = round(time.perf_counter() - t, 1)
            tick(f"Einzelnes Dokument mit {j} OCR-Thread(s): {alone[j]} s")
        for r in results:
            if r["alone_s"] is None:
                r["alone_s"] = alone.get(r["ocr_jobs"])
    finally:
        plog.setLevel(old_level)
    return {"system": info, "mode": mode, "pages_per_job": 3, "scenarios": results}

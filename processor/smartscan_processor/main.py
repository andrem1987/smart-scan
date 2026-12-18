"""Processor-Dienst: holt Jobs vom Controller und verarbeitet sie."""
from __future__ import annotations

import logging
import os
import socket
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from smartscan_common import VERSION
from smartscan_common.client import ControllerClient
from smartscan_common.logship import LogShipper
from smartscan_common import sysinfo

from .pipeline import Pipeline

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("smartscan.processor")


def default_name() -> str:
    """Name ohne WORKER_NAME: Docker-Containername (z. B. „smart-scan-processor-2“), sonst Hostname.

    Der Containername bleibt beim Neuerstellen und bei `--scale` stabil und eindeutig – anders als
    der Hostname im Container (zufällige ID)."""
    host = socket.gethostname()
    try:
        ip = socket.gethostbyname(host)
        rev = socket.gethostbyaddr(ip)[0].split(".")[0]
        if rev and rev != ip and not rev.startswith("localhost"):
            return rev
    except OSError:
        pass
    return host


def software(concurrency: int, ocr_jobs: int) -> dict:
    """Software-Stand für System → Detailfenster."""
    tess = sysinfo.run_version(["tesseract", "--version"])            # „tesseract 5.5.0“
    langs = []
    try:
        r = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=10)
        langs = [x.strip() for x in r.stdout.splitlines()[1:] if x.strip() and x.strip() != "osd"]
    except (OSError, subprocess.SubprocessError):
        pass
    return {"processor": VERSION, "ocrmypdf": sysinfo.run_version(["ocrmypdf", "--version"]),
            "tesseract": tess.split()[-1] if tess else "", "tesseract_langs": langs,
            "ghostscript": sysinfo.run_version(["gs", "--version"]), "jbig2": bool(shutil.which("jbig2")),
            "concurrency": concurrency, "ocr_jobs": ocr_jobs}


def main():
    url = os.environ.get("CONTROLLER_URL", "http://controller:8080")
    token = os.environ["NODE_TOKEN"]
    name = os.environ.get("WORKER_NAME", "").strip() or default_name()
    concurrency = int(os.environ.get("WORKER_CONCURRENCY", "1"))
    ocr_jobs = int(os.environ.get("OCR_JOBS", str(max(1, (os.cpu_count() or 2) // concurrency))))
    work = os.environ.get("WORK_DIR", "/work")
    os.makedirs(work, exist_ok=True)

    client = ControllerClient(url, token, node_id=f"worker:{name}", timeout=60)
    logging.getLogger().addHandler(LogShipper(client))
    sysinfo.start_reporter(client, lambda: software(concurrency, ocr_jobs), work)
    pool = ThreadPoolExecutor(max_workers=concurrency)
    active = threading.Semaphore(concurrency)
    log.info("smart-scan Processor %s startet: %s, %d parallel, %d OCR-Threads, Controller %s", VERSION, name,
             concurrency, ocr_jobs, url)
    poll = float(os.environ.get("POLL_INTERVAL", "3"))

    while True:
        if not active.acquire(timeout=5):
            _heartbeat(client, name, concurrency, busy=True)
            continue
        try:
            r = client.request("POST", "/api/worker/claim",
                               json={"name": name, "version": VERSION, "slots": concurrency,
                                     "ocr_jobs": ocr_jobs, "features": ["benchmark"]})
            if r.status_code == 200 and r.content:
                data = r.json()
                job = data.get("job")
                if data.get("benchmark"):
                    try:
                        _benchmark(client, data["benchmark"], work, name, concurrency)
                    finally:
                        active.release()
                    continue
            else:
                job = None
                # Verbindungs-/Token-/Proxy-Fehler meldet client.watch (einmal, dann nur alle 5 min)
                if r.status_code not in (200, 204) and not client.offline:
                    log.warning("Job-Abfrage: Controller antwortet mit HTTP %s %s", r.status_code, r.text[:200])
        except Exception as exc:  # noqa: BLE001
            log.debug("Job-Abfrage fehlgeschlagen: %s", exc)
            job = None
        if not job:
            active.release()
            time.sleep(max(poll, 10) if client.offline else poll)   # offline: seltener versuchen
            continue
        log.info("Job %s übernommen: %s, %d Seiten (Scanner %s)", job["id"][:8], job["profile_name"], len(job["pages"]),
                 job.get("scanner_name") or "–")

        def run(j=job):
            try:
                Pipeline(client, j, work, ocr_jobs).run()
            finally:
                active.release()

        pool.submit(run)


def _benchmark(client, task: dict, work: str, name: str, slots: int):
    """Performance-Test im Auftrag des Controllers (System → Processoren → Performance-Test)."""
    from . import benchmark
    bid = task["id"]
    stop = threading.Event()

    def beat():   # während des Tests weiter als „online, beschäftigt“ melden
        while not stop.wait(5):
            _heartbeat(client, name, slots, busy=True)

    threading.Thread(target=beat, daemon=True, name="bench-heartbeat").start()
    log.info("Performance-Test %s startet (%s)", bid[:8], task.get("mode", "schnell"))

    def report(percent, message):
        try:
            r = client.request("POST", f"/api/worker/benchmark/{bid}/progress",
                               json={"percent": round(percent, 1), "message": message}, timeout=10)
            return not (r.status_code == 409 or (r.status_code == 200 and r.json().get("cancel")))
        except Exception:  # noqa: BLE001
            return True

    try:
        result = benchmark.run(task, work, report)
        payload = {"result": result}
        log.info("Performance-Test %s fertig", bid[:8])
    except benchmark.Cancelled:
        payload = {"error": "abgebrochen", "cancelled": True}
        log.info("Performance-Test %s abgebrochen", bid[:8])
    except Exception as exc:  # noqa: BLE001
        log.exception("Performance-Test %s fehlgeschlagen", bid[:8])
        payload = {"error": f"{type(exc).__name__}: {exc}"}
    stop.set()
    try:
        client.request("POST", f"/api/worker/benchmark/{bid}/result", json=payload, retries=3, timeout=30)
    except Exception as exc:  # noqa: BLE001
        log.warning("Ergebnis des Performance-Tests konnte nicht gemeldet werden: %s", exc)


def _heartbeat(client, name, slots, busy):
    try:
        client.request("POST", "/api/worker/heartbeat", json={"name": name, "version": VERSION, "slots": slots,
                                                                "busy": busy}, timeout=10)
    except Exception:  # noqa: BLE001
        pass


if __name__ == "__main__":
    main()

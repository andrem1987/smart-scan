"""Ein Thread pro Scanner: Tasten/Sensoren abfragen, Scans ausführen."""
from __future__ import annotations

import logging
import os
import queue
import re
import signal
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone

from smartscan_common.logship import job_context

from . import sanebackend as sb
from . import scancmd

log = logging.getLogger("smartscan.device")


class DeviceWorker(threading.Thread):
    def __init__(self, agent, device: dict):
        super().__init__(daemon=True, name=f"dev:{device['name']}")
        self.agent = agent
        self.info = device
        self.name_ = device["name"]
        self.jobs: queue.Queue = queue.Queue()
        self.handle = None
        self.options: list[dict] = []
        self.present = True
        self.busy = False
        self.power_save = None
        self.paper = None
        self.error = None
        self.fail_since: float | None = None   # Verbindung abgebrochen – wird geprüft (z. B. ausgeschaltet)
        self.last_values: dict = {}
        self.cooldown_until = 0.0
        self.paper_since = None
        self.current_proc: subprocess.Popen | None = None
        self.current_job: str | None = None
        self.stop = False

    # ------------------------------------------------------------ Status
    def state(self) -> dict:
        return {"busy": self.busy, "power_save": self.power_save, "paper": self.paper, "error": self.error,
                "checking": self.fail_since is not None and self.error is None,
                "online": self.present, "function": self.last_values.get("function")}

    # ------------------------------------------------------------ Thread
    def run(self):
        interval = self.agent.button_interval
        while not self.stop:
            try:
                item = self.jobs.get_nowait()
            except queue.Empty:
                item = None
            if item:
                kind, payload = item
                self._close()
                if kind == "scan":
                    with job_context(payload.get("job_id", "")):
                        self._scan(payload)
                elif kind == "describe":
                    self._describe()
                continue
            if not self.present:
                self._close()
                self.fail_since, self.error = None, None
                time.sleep(1)
                continue
            try:
                if self.handle is None:
                    self.handle = self.agent.backend.open(self.name_)
                    self.options = self.handle.options
                    self.error = None
                    log.info("%s geöffnet – Tasten: %s", self.name_, sb.button_names(self.handle.sensors))
                values = self.handle.read_sensors()
                self._on_sensors(values)
                self.fail_since, self.error = None, None
            except Exception as exc:  # noqa: BLE001
                # Meist wurde der Scanner gerade ausgeschaltet oder abgezogen. Statt die rohe
                # SANE-Meldung („Error during device I/O“, „Invalid argument“) sofort als Fehler zu
                # melden: Geräteerkennung sofort anstoßen und abwarten. Ist das Gerät weg, wird es
                # als „aus“ angezeigt; bleibt es da und die Fehler halten an, erst dann als Fehler.
                now = time.time()
                if self.fail_since is None:
                    self.fail_since = now
                    log.info("%s: Verbindung unterbrochen (%s) – prüfe, ob das Gerät noch da ist", self.name_, exc)
                    self.agent.discover_now.set()
                elif now - self.fail_since > self.agent.error_grace and self.error != str(exc)[:200]:
                    log.warning("%s: %s", self.name_, exc)
                    self.error = str(exc)[:200]
                self._close()
                time.sleep(2)
                continue
            time.sleep(interval)
        self._close()

    def _close(self):
        if self.handle is not None:
            self.handle.close()
            self.handle = None

    # ------------------------------------------------------ Tasten/Sensoren
    def _on_sensors(self, values: dict):
        prev = self.last_values
        self.last_values = values
        self.power_save = bool(values.get("power-save")) if "power-save" in values else None
        if "page-loaded" in values:
            self.paper = bool(values["page-loaded"])
        if not prev or time.time() < self.cooldown_until:
            return
        for name in sb.button_names(self.handle.sensors):
            if values.get(name) and not prev.get(name):
                func = values.get("function")
                log.info("Taste %s gedrückt (Funktion %s) an %s", name, func, self.name_)
                self.cooldown_until = time.time() + 2
                threading.Thread(target=self.agent.on_button, args=(self, name, func), daemon=True).start()
                return
        self._paper_trigger(values)

    def _paper_trigger(self, values):
        cfg = self.agent.scanner_config(self.name_)
        trig = (cfg or {}).get("paper_trigger") or {}
        if not trig.get("enabled") or "page-loaded" not in values:
            return
        if values["page-loaded"]:
            self.paper_since = self.paper_since or time.time()
            if time.time() - self.paper_since >= float(trig.get("delay_s") or 3):
                self.paper_since = None
                self.cooldown_until = time.time() + 5
                threading.Thread(target=self.agent.on_button, args=(self, "paper", None), daemon=True).start()
        else:
            self.paper_since = None

    # ----------------------------------------------------------- Optionen
    def describe_now(self):
        self.jobs.put(("describe", None))

    def _describe(self):
        try:
            h = self.agent.backend.open(self.name_)
            self.options = h.options
            h.close()
            payload = [{k: v for k, v in o.items() if k != "index"} for o in self.options]
            self.agent.client.post_json("/api/agent/options", {"device": self.name_, "options": payload})
        except Exception as exc:  # noqa: BLE001
            self.agent.client.post_json("/api/agent/options", {"device": self.name_, "options": [], "error": str(exc)})

    # --------------------------------------------------------------- Scan
    def enqueue_scan(self, job: dict):
        self.jobs.put(("scan", job))

    def cancel(self, job_id: str):
        if self.current_job == job_id and self.current_proc and self.current_proc.poll() is None:
            log.info("Breche Scan %s ab", job_id[:8])
            self.current_proc.send_signal(signal.SIGINT)
            try:
                self.current_proc.wait(5)
            except subprocess.TimeoutExpired:
                self.current_proc.kill()

    def _report(self, job_id, state, message, level="info", **kw):
        try:
            r = self.agent.client.request("POST", f"/api/agent/jobs/{job_id}/state",
                                          json={"state": state, "message": message, "level": level, **kw}, timeout=10)
            return r.ok and r.json().get("cancelled")
        except Exception:  # noqa: BLE001
            return None

    def _scan(self, job: dict):
        job_id = job["job_id"]
        offline = job.get("offline", False)
        self.busy = True
        self.current_job = job_id
        spool = self.agent.spool
        d = spool.job_dir(job_id)
        scan = job["scan"]
        meta = {"job_id": job_id, "device": self.name_, "profile_id": job.get("profile_id"), "offline": offline,
                "trigger": job.get("trigger", {}), "created_at": job.get("created_at") or
                datetime.now(timezone.utc).replace(tzinfo=None).isoformat(), "state": "scanning", "pages": []}
        spool.write_meta(job_id, meta)
        try:
            if not self.options:
                h = self.agent.backend.open(self.name_)
                self.options = h.options
                h.close()
            fmt = self.agent.scan_format
            ext = "tif" if fmt == "tiff" else "png"
            cmd, warnings, info = scancmd.build(self.name_, scan, self.options, os.path.join(d, f"page_%04d.{ext}"), fmt)
            if info.get("format") == "tiff" and fmt != "tiff":
                log.info("Scan %s: automatische Längenerkennung aktiv → TIFF statt PNG", job_id[:8])
            for w in warnings:
                self._report(job_id, "scanning", f"Hinweis: {w}", level="warning")
            if info.get("skipped_options"):
                self._report(job_id, "scanning", "Vom Gerät nicht unterstützt, übersprungen: "
                             + ", ".join(info["skipped_options"]), level="warning")
            self._report(job_id, "scanning", "Scan läuft …",
                         scan_info={"command": " ".join(cmd), "agent": self.agent.name, "device": self.name_,
                                    "agent_version": self.agent.version, **info})
            log.info("Scan %s: %s", job_id[:8], " ".join(cmd))
            pages, rc, stderr = self.agent.backend.run_scan(self, cmd, d, job_id)
            # Treiber lehnt eine (modusabhängige) Option als inaktiv ab: ohne sie erneut versuchen.
            # scanimage prüft alle Optionen vor dem ersten Blatt, es wurde also noch nichts eingezogen.
            for _ in range(4):
                bad = scancmd.inactive_option(stderr)
                if rc == 0 or not bad or f"--{bad}" not in " ".join(cmd) or any(re.match(r"page_\d+", f) for f in os.listdir(d)):
                    break
                self._report(job_id, "scanning", f"Hinweis: Option --{bad} ist bei diesem Gerät/Modus nicht aktiv – "
                             "Scan wird ohne sie wiederholt", level="warning")
                cmd = scancmd.strip_option(cmd, bad)
                info.setdefault("skipped_options", []).append(f"{bad} (vom Treiber als inaktiv abgelehnt)")
                log.info("Scan %s ohne --%s wiederholt: %s", job_id[:8], bad, " ".join(cmd))
                pages, rc, stderr = self.agent.backend.run_scan(self, cmd, d, job_id)
            duplex = info.get("duplex", "simplex") in ("duplex", "auto")
            files = sorted(f for f in os.listdir(d) if re.match(r"page_\d+\.(png|tif)$", f))
            meta["pages"] = [{"index": i, "file": f,
                              "side": ("front" if i % 2 == 1 else "back") if duplex else "front",
                              "sheet": (i + 1) // 2 if duplex else i}
                             for i, f in enumerate(files, start=1)]
            meta["scan_info"] = {"command": " ".join(cmd), "return_code": rc, "stderr": stderr[-2000:], **info}
            if self.cancelled_flag(job_id):
                return
            ok_rc = rc == 0 or (rc == 7 and files)  # 7 = Einzug leer
            if not files:
                msg = "Kein Papier im Einzug" if rc == 7 else f"Scan fehlgeschlagen (Code {rc}): {stderr.strip()[-300:]}"
                if not offline:
                    self._report(job_id, "failed", msg, level="error")
                return
            if not ok_rc:
                self._report(job_id, "scanning", f"Scan vorzeitig beendet (Code {rc}): {stderr.strip()[-300:]} – "
                             f"{len(files)} Seiten werden trotzdem verarbeitet", level="warning")
            meta["state"] = "scanned"
            spool.write_meta(job_id, meta)
            spool.wake.set()
        except Exception as exc:  # noqa: BLE001
            log.exception("Scan %s fehlgeschlagen", job_id[:8])
            self._report(job_id, "failed", f"Agent-Fehler: {exc}", level="error")
        finally:
            if meta.get("state") != "scanned":
                import shutil
                shutil.rmtree(d, ignore_errors=True)
            self.busy = False
            self.current_job = None
            self.current_proc = None
            self.cooldown_until = time.time() + 2

    def cancelled_flag(self, job_id) -> bool:
        return bool(self._report(job_id, "scanning", ""))  # leere Meldung = nur Abfrage


def run_scanimage(worker: DeviceWorker, cmd: list[str], out_dir: str, job_id: str):
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=out_dir)
    worker.current_proc = proc
    stderr_lines: list[str] = []

    def _err():
        for line in proc.stderr:
            stderr_lines.append(line)
    t = threading.Thread(target=_err, daemon=True)
    t.start()
    pages = 0
    last = 0.0
    for line in proc.stdout:
        if line.strip().endswith((".png", ".tif")):
            pages += 1
            if time.time() - last > 1:
                last = time.time()
                if worker._report(job_id, "scanning", f"{pages} Seiten gescannt", pages=pages):
                    worker.cancel(job_id)
    rc = proc.wait()
    t.join(2)
    return pages, rc, "".join(stderr_lines)


def new_job_id() -> str:
    return str(uuid.uuid4())

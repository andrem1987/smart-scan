"""Lokaler Puffer: Scans landen zuerst hier und werden dann hochgeladen.

Ist der Controller nicht erreichbar, bleiben sie liegen und werden später
nachgeliefert – Scannen per Taste funktioniert also auch offline.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time

from smartscan_common.client import ControllerClient

log = logging.getLogger("smartscan.spool")


class Spool:
    def __init__(self, root: str, client: ControllerClient):
        self.root = root
        self.c = client
        self.wake = threading.Event()
        os.makedirs(root, exist_ok=True)

    def job_dir(self, job_id: str) -> str:
        d = os.path.join(self.root, "jobs", job_id)
        os.makedirs(d, exist_ok=True)
        return d

    def write_meta(self, job_id: str, meta: dict):
        path = os.path.join(self.job_dir(job_id), "meta.json")
        tmp = path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(meta, fh, default=str)
        os.replace(tmp, path)

    def read_meta(self, job_id: str) -> dict:
        with open(os.path.join(self.job_dir(job_id), "meta.json")) as fh:
            return json.load(fh)

    # Offline-Konfiguration ----------------------------------------------
    def save_config(self, cfg: dict):
        with open(os.path.join(self.root, "config.json"), "w") as fh:
            json.dump(cfg, fh)

    def load_config(self) -> dict:
        try:
            with open(os.path.join(self.root, "config.json")) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    # Uploader -------------------------------------------------------------
    def loop(self):
        while not (getattr(self, "stopped", None) and self.stopped.is_set()):
            self.wake.wait(timeout=10)
            self.wake.clear()
            jobs_root = os.path.join(self.root, "jobs")
            if not os.path.isdir(jobs_root):
                continue
            for job_id in sorted(os.listdir(jobs_root)):
                try:
                    meta = self.read_meta(job_id)
                except (OSError, ValueError):
                    continue
                if meta.get("state") != "scanned":
                    continue
                try:
                    self._upload(job_id, meta)
                except Exception as exc:  # noqa: BLE001
                    if self.c.offline:   # Controller weg: meldet client.watch; Scans bleiben im Spool
                        log.debug("Upload von Job %s wartet auf den Controller: %s", job_id[:8], exc)
                        break
                    log.warning("Upload von Job %s fehlgeschlagen (wird wiederholt): %s", job_id[:8], exc)
                    time.sleep(5)

    def _upload(self, job_id: str, meta: dict):
        d = self.job_dir(job_id)
        if meta.get("offline") and not meta.get("registered"):
            r = self.c.request("POST", "/api/agent/jobs", json={
                "job_id": job_id, "device": meta["device"], "profile_id": meta["profile_id"],
                "trigger": meta.get("trigger", {}), "created_at": meta.get("created_at")})
            if r.status_code == 404:
                log.error("Offline-Job %s: Scanner/Profil unbekannt – verworfen", job_id[:8])
                shutil.rmtree(d, ignore_errors=True)
                return
            r.raise_for_status()
            meta["registered"] = True
            self.write_meta(job_id, meta)
        self.c.request("POST", f"/api/agent/jobs/{job_id}/state",
                       json={"state": "uploading", "message": f"{len(meta['pages'])} Seiten werden übertragen",
                             "pages": len(meta["pages"])})
        uploaded = set(meta.get("uploaded", []))
        for p in meta["pages"]:
            if p["index"] in uploaded:
                continue
            with open(os.path.join(d, p["file"]), "rb") as fh:
                r = self.c.request("POST", f"/api/agent/jobs/{job_id}/pages", timeout=300,
                                   data={"index": p["index"], "side": p["side"], "sheet": p["sheet"]},
                                   files={"file": (p["file"], fh,
                                                   "image/tiff" if p["file"].endswith(".tif") else "image/png")})
            if r.status_code == 409:
                log.info("Job %s wurde abgebrochen – lokale Daten werden gelöscht", job_id[:8])
                shutil.rmtree(d, ignore_errors=True)
                return
            r.raise_for_status()
            uploaded.add(p["index"])
            meta["uploaded"] = sorted(uploaded)
            self.write_meta(job_id, meta)
        r = self.c.request("POST", f"/api/agent/jobs/{job_id}/scanned",
                           json={"pages": len(meta["pages"]), "scan_info": meta.get("scan_info", {})})
        r.raise_for_status()
        shutil.rmtree(d, ignore_errors=True)
        log.info("Job %s übertragen (%d Seiten)", job_id[:8], len(meta["pages"]))

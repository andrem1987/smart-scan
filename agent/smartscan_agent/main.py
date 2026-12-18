"""smart-scan Agent: läuft am Scanner (z. B. Raspberry Pi), meldet Geräte,
reagiert auf Tasten und führt Scans aus."""
from __future__ import annotations

import logging
import os
import socket
import threading
from datetime import datetime, timezone

from smartscan_common import VERSION
from smartscan_common.client import ControllerClient
from smartscan_common.logship import LogShipper
from smartscan_common import sysinfo

from .device import DeviceWorker, new_job_id
from .spool import Spool

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("smartscan.agent")


class Agent:
    def __init__(self, env: dict | None = None, backend=None):
        """env: Einstellungen statt Umgebungsvariablen (eingebauter Simulator im Controller);
        backend: fertiges Backend statt SANE/Simulator nach SMARTSCAN_SIMULATE."""
        env = os.environ if env is None else env
        self.version = VERSION
        self.stopped = threading.Event()
        self.name = env.get("AGENT_NAME") or socket.gethostname()
        spool_dir = env.get("SPOOL_DIR", "/spool")
        # Stabile, eindeutige Kennung – auch wenn mehrere Pis denselben Hostnamen
        # (z. B. „raspberrypi“) oder AGENT_NAME haben. Wird im Spool-Volume gespeichert.
        self.agent_id = env.get("AGENT_ID") or self._persistent_id(spool_dir)
        self.node_id = f"agent:{self.agent_id}"
        self.client = ControllerClient(env.get("CONTROLLER_URL", "http://controller:8080"),
                                       env["NODE_TOKEN"], self.node_id, timeout=20)
        if env is os.environ:
            logging.getLogger().addHandler(LogShipper(self.client))   # Log unter System → Agents
        self.spool = Spool(spool_dir, self.client)
        self.spool_dir = spool_dir
        self.sane_backends = env.get("SANE_BACKENDS", "")
        self.spool.stopped = self.stopped
        self.button_interval = float(env.get("BUTTON_POLL_INTERVAL", "0.25"))
        # png: kleiner Upload, braucht CPU zum Komprimieren; tiff: unkomprimiert, ideal für schwache Pis (Pi 2/Zero 2)
        self.scan_format = "tiff" if env.get("SCAN_FORMAT", "png").lower() in ("tif", "tiff") else "png"
        self.poll_interval = float(env.get("POLL_INTERVAL", "2"))
        self.discovery_interval = float(env.get("DISCOVERY_INTERVAL", "20"))
        # So lange nach einem Verbindungsabbruch „wird geprüft“ statt „Fehler“ (Erkennung dauert einige Sekunden)
        self.error_grace = float(env.get("ERROR_GRACE", "30"))
        self.ignore = [x.strip() for x in env.get("IGNORE_DEVICES", "").split(",") if x.strip()]
        if backend is not None:
            self.backend = backend
        elif env.get("SMARTSCAN_SIMULATE", "").lower() in ("1", "true", "yes"):
            from .backends import SimBackend
            self.backend = SimBackend()
        else:
            from .backends import SaneBackend
            self.backend = SaneBackend()
        self.devices: dict[str, DeviceWorker] = {}
        self.config = self.spool.load_config()
        self.config_version = None
        self.discover_now = threading.Event()

    @staticmethod
    def _persistent_id(spool_dir: str) -> str:
        os.makedirs(spool_dir, exist_ok=True)
        path = os.path.join(spool_dir, "agent-id")
        try:
            with open(path) as fh:
                aid = fh.read().strip()
            if aid:
                return aid
        except OSError:
            pass
        import uuid
        aid = uuid.uuid4().hex[:12]
        with open(path, "w") as fh:
            fh.write(aid + "\n")
        log.info("Neue Agent-Kennung erzeugt: %s (gespeichert in %s)", aid, path)
        return aid

    # ------------------------------------------------------------ Geräte
    def discovery_loop(self):
        while not self.stopped.is_set():
            try:
                found = [d for d in self.backend.list_devices()
                         if not any(d["name"].startswith(p) for p in self.ignore)]
                names = {d["name"] for d in found}
                for d in found:
                    w = self.devices.get(d["name"])
                    if not w:
                        log.info("Neues Gerät: %s (%s %s)", d["name"], d["vendor"], d["model"])
                        w = DeviceWorker(self, d)
                        self.devices[d["name"]] = w
                        w.start()
                    w.present = True
                for name, w in self.devices.items():
                    # Ein vom Agent geöffnetes Gerät fehlt in der Liste anderer Prozesse – solange das
                    # Abfragen der Tasten klappt, ist es da. Ausgeschaltet → Lesefehler → Handle zu.
                    in_use = w.busy or (w.handle is not None and not w.error)
                    if name not in names and w.present and not in_use:
                        log.info("Gerät verschwunden (ausgeschaltet?): %s", name)
                        w.present = False
            except Exception as exc:  # noqa: BLE001
                log.warning("Geräteerkennung fehlgeschlagen: %s", exc)
            self.discover_now.wait(self.discovery_interval)
            self.discover_now.clear()

    def scanner_config(self, device: str) -> dict | None:
        for sc in self.config.get("scanners", []):
            if sc["device"] == device:
                return sc
        return None

    # ------------------------------------------------------------- Tasten
    def on_button(self, worker: DeviceWorker, button: str, function):
        job_id = new_job_id()
        try:
            r = self.client.post_json("/api/agent/button", {"device": worker.name_, "button": button,
                                                            "function": function, "job_id": job_id})
            job = r.get("job")
            if job:
                worker.enqueue_scan(job)
            else:
                log.info("Taste %s/%s an %s ist nicht belegt", button, function, worker.name_)
            return
        except Exception as exc:  # noqa: BLE001
            log.warning("Taste %s/%s: Controller nicht erreichbar – Scan mit gespeicherter Offline-Konfiguration "
                        "(%s)", button, function, type(exc).__name__)
        cfg = self.scanner_config(worker.name_)
        if not cfg:
            return
        mapping = None
        if button == "paper":
            pid = (cfg.get("paper_trigger") or {}).get("profile_id")
            mapping = {"profile_id": pid} if pid else None
        else:
            cands = [b for b in cfg.get("buttons", []) if b.get("button") == button]
            exact = [b for b in cands if b.get("function") not in (None, "") and function is not None
                     and int(b["function"]) == int(function)]
            anyf = [b for b in cands if b.get("function") in (None, "")]
            mapping = (exact or anyf or [None])[0]
        prof = (cfg.get("profiles") or {}).get(str(mapping["profile_id"])) if mapping else None
        if not prof:
            return
        worker.enqueue_scan({"job_id": job_id, "device": worker.name_, "scan": prof["scan"], "offline": True,
                             "profile_id": mapping["profile_id"], "trigger": {"button": button, "function": function},
                             "created_at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat()})

    # --------------------------------------------------------- Hauptloop
    def poll_loop(self):
        while not self.stopped.is_set():
            try:
                r = self.client.post_json("/api/agent/poll", {
                    "name": self.name, "version": self.version, "hostname": socket.gethostname(),
                    "devices": [dict(w.info) for w in self.devices.values() if w.present],
                    "states": {n: w.state() for n, w in self.devices.items() if w.present},
                })
                if r.get("config_version") != self.config_version:
                    cfg = self.client.get_json("/api/agent/config")
                    self.config = cfg
                    self.config_version = cfg.get("config_version")
                    self.spool.save_config(cfg)
                    log.info("Konfiguration %s geladen (%d Scanner)", self.config_version, len(cfg.get("scanners", [])))
                for cmd in r.get("commands", []):
                    self.handle(cmd)
            except Exception as exc:  # noqa: BLE001
                # Verbindungsprobleme meldet client.watch (einmal, dann nur alle 5 min) – sonst Warnung
                (log.debug if self.client.offline else log.warning)("Abfrage beim Controller fehlgeschlagen: %s", exc)
            self.stopped.wait(max(self.poll_interval, 5) if self.client.offline else self.poll_interval)

    def handle(self, cmd: dict):
        t = cmd.get("type")
        if t == "scan":
            job = cmd["job"]
            w = self.devices.get(job["device"])
            if not w or not w.present:
                self.client.request("POST", f"/api/agent/jobs/{job['job_id']}/state",
                                    json={"state": "failed", "message": "Scanner ist nicht verbunden/ausgeschaltet",
                                          "level": "error"})
                return
            w.enqueue_scan(job)
        elif t == "cancel":
            for w in self.devices.values():
                w.cancel(cmd["job_id"])
        elif t == "discover":
            self.discover_now.set()
        elif t == "describe":
            w = self.devices.get(cmd["device"])
            if w:
                w.describe_now()
            else:
                self.client.post_json("/api/agent/options", {"device": cmd["device"], "options": [],
                                                             "error": "Gerät nicht gefunden"})
        elif t == "sim_button" and hasattr(self.backend, "press"):
            self.backend.press(cmd.get("button", "scan"), cmd.get("function"))

    def stop(self):
        """Beenden (eingebauter Simulator abgeschaltet): Schleifen und Geräte-Threads laufen aus."""
        self.stopped.set()
        self.discover_now.set()
        self.spool.wake.set()
        for w in self.devices.values():
            w.stop = True

    def run(self):
        if self.backend.name == "sane":
            from . import sanebackend
            sanebackend.restrict_backends()
        log.info("smart-scan Agent %s startet: Name „%s“, Kennung %s (Backend: %s), Controller %s", self.version,
                 self.name, self.node_id, self.backend.name, self.client.base)
        threading.Thread(target=self.discovery_loop, daemon=True, name="discovery").start()
        threading.Thread(target=self.spool.loop, daemon=True, name="uploader").start()
        sysinfo.start_reporter(self.client, self.software, self.spool_dir, stop=self.stopped)
        self.spool.wake.set()
        self.poll_loop()

    def software(self) -> dict:
        """Software-Stand für System → Detailfenster."""
        sw = {"agent": self.version, "backend": self.backend.name}
        if self.backend.name == "sane":
            v = sysinfo.run_version(["scanimage", "--version"])      # „scanimage (sane-backends) 1.3.1; …“
            sw["sane"] = v.split(")")[1].split(";")[0].strip() if ")" in v else v
            sw["sane_backends"] = self.sane_backends or "alle"
        return sw


def main():
    Agent().run()


if __name__ == "__main__":
    main()

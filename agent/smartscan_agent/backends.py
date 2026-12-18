"""Backends: echtes SANE oder ein Simulator (SMARTSCAN_SIMULATE=1) zum Testen ohne Scanner."""
from __future__ import annotations

import logging
import os
import random
import threading
import time

from . import sanebackend as sb
from .device import run_scanimage

log = logging.getLogger("smartscan.agent")


class SaneBackend:
    name = "sane"

    def list_devices(self):
        return sb.list_devices()

    def __init__(self):
        self.proc_devices: set[str] = set()   # Geräte, die nur ein frischer Prozess sieht

    def open(self, device):
        if device not in self.proc_devices:
            try:
                return sb.Handle(device)
            except sb.NotInProcess as exc:
                log.warning("%s: für den Agent-Prozess unsichtbar (%s) – vermutlich nach dem Start eingeschaltet "
                            "oder eingesteckt. Öffne ihn ab jetzt in einem eigenen Prozess.", device, exc)
                self.proc_devices.add(device)
        from .sanehelper import ProcHandle
        try:
            return ProcHandle(device)
        except OSError as exc:
            raise OSError(f"Scanner lässt sich nicht öffnen ({exc}). Scanner aus- und wieder einschalten; "
                          "hilft das nicht, den Agent-Container neu starten.") from exc

    def run_scan(self, worker, cmd, out_dir, job_id):
        return run_scanimage(worker, cmd, out_dir, job_id)


# ------------------------------------------------------------- Simulator
SIM_DEVICE = {"name": f"sim:fi-6130dj:{os.environ.get('SIM_SERIAL', '0001')}", "vendor": "FUJITSU",
              "model": "fi-6130dj (Simulator)", "type": "scanner"}
SIM_OPTIONS = [
    {"name": "mode", "title": "Scan mode", "type": "string", "cap": 5, "active": True, "sensor": False,
     "choices": ["Lineart", "Halftone", "Gray", "Color"], "value": "Lineart", "desc": "", "unit": 0, "advanced": False},
    {"name": "source", "title": "Scan source", "type": "string", "cap": 5, "active": True, "sensor": False,
     "choices": ["ADF Front", "ADF Back", "ADF Duplex"], "value": "ADF Front", "desc": "", "unit": 0, "advanced": False},
    {"name": "resolution", "title": "Resolution", "type": "int", "cap": 5, "active": True, "sensor": False,
     "range": {"min": 50, "max": 600, "quant": 1}, "value": 600, "desc": "", "unit": 4, "advanced": False},
    {"name": "page-width", "title": "Paper width", "type": "fixed", "cap": 5, "active": True, "sensor": False,
     "range": {"min": 0, "max": 221.1, "quant": 0}, "value": 215.8, "desc": "", "unit": 3, "advanced": False},
    {"name": "page-height", "title": "Paper height", "type": "fixed", "cap": 5, "active": True, "sensor": False,
     "range": {"min": 0, "max": 863.6, "quant": 0}, "value": 279.4, "desc": "", "unit": 3, "advanced": False},
    {"name": "tl-x", "type": "fixed", "cap": 5, "active": True, "sensor": False, "range": {"min": 0, "max": 221.1, "quant": 0}, "title": "", "desc": "", "unit": 3, "advanced": False},
    {"name": "tl-y", "type": "fixed", "cap": 5, "active": True, "sensor": False, "range": {"min": 0, "max": 863.6, "quant": 0}, "title": "", "desc": "", "unit": 3, "advanced": False},
    {"name": "br-x", "type": "fixed", "cap": 5, "active": True, "sensor": False, "range": {"min": 0, "max": 221.1, "quant": 0}, "title": "", "desc": "", "unit": 3, "advanced": False},
    {"name": "br-y", "type": "fixed", "cap": 5, "active": True, "sensor": False, "range": {"min": 0, "max": 863.6, "quant": 0}, "title": "", "desc": "", "unit": 3, "advanced": False},
    {"name": "brightness", "title": "Brightness", "type": "int", "cap": 5, "active": True, "sensor": False,
     "range": {"min": -127, "max": 127, "quant": 1}, "value": 0, "desc": "", "unit": 0, "advanced": False},
    {"name": "contrast", "title": "Contrast", "type": "int", "cap": 5, "active": True, "sensor": False,
     "range": {"min": -127, "max": 127, "quant": 1}, "value": 0, "desc": "", "unit": 0, "advanced": False},
    {"name": "ald", "title": "Auto length detection", "type": "bool", "cap": 69, "active": True, "sensor": False, "value": False, "desc": "", "unit": 0, "advanced": True},
    {"name": "df-action", "title": "DF action", "type": "string", "cap": 69, "active": True, "sensor": False,
     "choices": ["Default", "Continue", "Stop"], "value": "Default", "desc": "", "unit": 0, "advanced": True},
    {"name": "buffermode", "title": "Buffer mode", "type": "string", "cap": 69, "active": True, "sensor": False,
     "choices": ["Default", "Off", "On"], "value": "Default", "desc": "", "unit": 0, "advanced": True},
    {"name": "prepick", "title": "Prepick", "type": "string", "cap": 69, "active": True, "sensor": False,
     "choices": ["Default", "Off", "On"], "value": "Default", "desc": "", "unit": 0, "advanced": True},
    {"name": "sleeptimer", "title": "Sleep timer", "type": "int", "cap": 69, "active": True, "sensor": False,
     "range": {"min": 0, "max": 60, "quant": 1}, "value": 0, "desc": "", "unit": 0, "advanced": True},
    {"name": "swskip", "title": "Software blank skip percentage", "type": "fixed", "cap": 5, "active": True, "sensor": False,
     "range": {"min": 0, "max": 100, "quant": 0.1}, "value": 0, "desc": "", "unit": 5, "advanced": False},
    {"name": "page-loaded", "title": "Page loaded", "type": "bool", "cap": 70, "active": True, "sensor": True, "desc": "", "unit": 0, "advanced": True},
    {"name": "power-save", "title": "Power saving", "type": "bool", "cap": 70, "active": True, "sensor": True, "desc": "", "unit": 0, "advanced": True},
    {"name": "email", "title": "Email button", "type": "bool", "cap": 70, "active": True, "sensor": True, "desc": "", "unit": 0, "advanced": True},
    {"name": "scan", "title": "Scan button", "type": "bool", "cap": 70, "active": True, "sensor": True, "desc": "", "unit": 0, "advanced": True},
    {"name": "function", "title": "Function", "type": "int", "cap": 70, "active": True, "sensor": True, "desc": "", "unit": 0, "advanced": True},
]


class SimHandle:
    def __init__(self, backend):
        self.b = backend
        self.options = [dict(o, index=i) for i, o in enumerate(SIM_OPTIONS, start=1)]
        self.sensors = [o for o in self.options if o["sensor"]]

    def close(self):
        pass

    def read_sensors(self):
        if self.b.powered_off():
            raise OSError("Error during device I/O")
        with self.b.lock:
            vals = {"page-loaded": True, "power-save": False, "function": self.b.function,
                    "scan": self.b.pressed == "scan", "email": self.b.pressed == "email"}
            if self.b.pressed and time.time() - self.b.pressed_at > 0.6:
                self.b.pressed = None
        return vals


class SimBackend:
    """Simuliert einen fi-6130 inkl. Tasten und liefert realistische Testseiten.

    Die Testvorlage (Stapel) kommt aus ``settings()`` – im Controller-Simulator aus der Oberfläche,
    sonst aus SIM_STACK/SIM_SHEETS. Seiten werden mit Pillow gezeichnet (kein OpenCV nötig)."""
    name = "sim"

    def __init__(self, settings=None):
        self.lock = threading.Lock()
        self.pressed = None
        self.pressed_at = 0.0
        self.function = 1
        self.settings = settings or (lambda: {"stack": os.environ.get("SIM_STACK", "gemischt"),
                                              "sheets": int(os.environ.get("SIM_SHEETS", "3"))})

    def press(self, button: str, function: int | None):
        with self.lock:
            self.pressed = button
            self.pressed_at = time.time()
            if function is not None:
                self.function = int(function)

    @staticmethod
    def powered_off() -> bool:
        """Test: Datei aus SIM_POWER_FILE enthält „off“ → Scanner gilt als ausgeschaltet."""
        f = os.environ.get("SIM_POWER_FILE")
        try:
            return bool(f) and open(f).read().strip() == "off"
        except OSError:
            return False

    def list_devices(self):
        if self.powered_off():
            time.sleep(2)   # wie scanimage -L
            return []
        return [SIM_DEVICE]

    def open(self, device):
        if self.powered_off():
            raise OSError("Invalid argument")
        return SimHandle(self)

    def run_scan(self, worker, cmd, out_dir, job_id):
        from . import simpages
        args = dict(zip(cmd, cmd[1:]))
        # Wie der echte Fujitsu-Treiber: ht-* nur im Halbton-Modus und nur mit Diffusions-Hardware aktiv
        for opt in ("--ht-type", "--ht-pattern"):
            if opt in cmd and (args.get("--mode") != "Halftone" or os.environ.get("SIM_HT_INACTIVE")):
                return [], 1, f"scanimage: attempted to set inactive option {opt[2:]}\n"
        st = self.settings() or {}
        dpi = int(float(args.get("--resolution", 300)))
        duplex = "Duplex" in args.get("--source", "")
        width = float(args.get("--page-width", 210))
        height = float(args.get("--page-height", 307))
        auto_len = "--ald=yes" in cmd
        ext = "tif" if "--format=tiff" in cmd else "png"
        idx = 0
        for sheet in simpages.stack(st.get("stack") or "gemischt", int(st.get("sheets") or 3)):
            for side, draw in (("front", sheet[0]), ("back", sheet[1])):
                if side == "back" and not duplex:
                    continue
                idx += 1
                img = simpages.render(draw, dpi=dpi, width_mm=width, height_mm=height, auto_length=auto_len,
                                      mode=args.get("--mode", "Gray"), seed=idx, side=side)
                img.save(os.path.join(out_dir, f"page_{idx:04d}.{ext}"), dpi=(dpi, dpi))
                worker._report(job_id, "scanning", f"{idx} Seiten gescannt", pages=idx)
                time.sleep(0.15 + random.random() * 0.2)
        return idx, 7, "scanimage: sane_start: Document feeder out of documents\n"

"""Backends: echtes SANE oder ein Simulator (SMARTSCAN_SIMULATE=1) zum Testen ohne Scanner."""
from __future__ import annotations

import os
import random
import threading
import time

from . import sanebackend as sb
from .device import run_scanimage


class SaneBackend:
    name = "sane"

    def list_devices(self):
        return sb.list_devices()

    def open(self, device):
        return sb.Handle(device)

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
    """Simuliert einen fi-6130 inkl. Tasten. Erzeugt Testseiten (Text vorn, gelochte leere Rückseite)."""
    name = "sim"

    def __init__(self):
        self.lock = threading.Lock()
        self.pressed = None
        self.pressed_at = 0.0
        self.function = 1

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
        import cv2
        import numpy as np
        args = dict(zip(cmd, cmd[1:]))
        # Wie der echte Fujitsu-Treiber: ht-* nur im Halbton-Modus und nur mit Diffusions-Hardware aktiv
        for opt in ("--ht-type", "--ht-pattern"):
            if opt in cmd and (args.get("--mode") != "Halftone" or os.environ.get("SIM_HT_INACTIVE")):
                return [], 1, f"scanimage: attempted to set inactive option {opt[2:]}\n"
        dpi = int(args.get("--resolution", 300))
        duplex = "Duplex" in args.get("--source", "")
        color = args.get("--mode", "Gray")
        sheets = int(os.environ.get("SIM_SHEETS", "3"))
        w, h = int(210 / 25.4 * dpi), int(297 / 25.4 * dpi)
        mm = dpi / 25.4
        idx = 0
        for sheet in range(1, sheets + 1):
            sides = ["front", "back"] if duplex else ["front"]
            for side in sides:
                idx += 1
                img = np.full((h, w), 245 if color != "Lineart" else 255, np.uint8)
                if side == "front":
                    for i in range(30):
                        cv2.putText(img, f"Seite {sheet} - Zeile {i + 1}: Lorem ipsum dolor sit amet",
                                    (int(25 * mm), int((30 + i * 8) * mm)), cv2.FONT_HERSHEY_SIMPLEX,
                                    dpi / 220, 20, max(1, dpi // 120), cv2.LINE_AA)
                    x = int(12 * mm)
                else:
                    x = w - int(12 * mm)
                    if sheet == 2:  # eine Rückseite mit Notiz
                        cv2.putText(img, "Notiz: bitte bezahlen", (int(60 * mm), int(200 * mm)),
                                    cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, dpi / 150, 30, max(1, dpi // 100), cv2.LINE_AA)
                for y in (h // 2 - int(40 * mm), h // 2 + int(40 * mm)):
                    cv2.circle(img, (x, y), int(3 * mm), 0 if color == "Lineart" else 255, -1)
                noise = np.random.default_rng(idx).random((h, w)) < 0.0005
                img[noise] = 60
                if color == "Color":
                    img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
                ext = "tif" if "--format=tiff" in cmd else "png"
                cv2.imwrite(os.path.join(out_dir, f"page_{idx:04d}.{ext}"), img)
                worker._report(job_id, "scanning", f"{idx} Seiten gescannt", pages=idx)
                time.sleep(0.3 + random.random() * 0.3)
        return idx, 7, "scanimage: sane_start: Document feeder out of documents\n"

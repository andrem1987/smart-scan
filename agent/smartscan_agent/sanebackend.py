"""Zugriff auf SANE: Geräteliste, Optionen, Sensoren/Tasten.

python-sane ist nicht threadsicher; alle Aufrufe laufen über ``LOCK``.
Gescannt wird mit ``scanimage`` in einem eigenen Prozess – dafür muss das
Geräte-Handle vorher geschlossen werden (siehe device.py).
"""
from __future__ import annotations

import logging
import threading

log = logging.getLogger("smartscan.sane")
LOCK = threading.RLock()

TYPE_NAMES = {0: "bool", 1: "int", 2: "fixed", 3: "string", 4: "button", 5: "group"}
CAP_SOFT_SELECT, CAP_HARD_SELECT, CAP_SOFT_DETECT, CAP_EMULATED, CAP_AUTOMATIC, CAP_INACTIVE, CAP_ADVANCED = (
    1, 2, 4, 8, 16, 32, 64)

# Sensoren, die einen Zustand melden (keine Tasten)
STATE_SENSORS = {
    "page-loaded", "top-edge", "cover-open", "power-save", "double-feed", "omr-df", "card-loaded",
    "manual-feed", "ink-low", "a3-paper", "b4-paper", "a4-paper", "b5-paper", "error-code", "skew-angle",
    "ink-remain", "density", "function", "hopper", "adf-loaded", "paper-loaded",
}

try:
    import sane  # type: ignore
    HAVE_SANE = True
except Exception:  # noqa: BLE001
    sane = None
    HAVE_SANE = False

_initialized = False


def init():
    global _initialized
    if not HAVE_SANE:
        raise RuntimeError("python3-sane ist nicht installiert")
    with LOCK:
        if not _initialized:
            ver = sane.init()
            log.info("SANE initialisiert: %s", ver)
            _initialized = True


def list_devices() -> list[dict]:
    init()
    with LOCK:
        devs = sane.get_devices(False)
    return [{"name": d[0], "vendor": d[1], "model": d[2], "type": d[3]} for d in devs]


class Handle:
    """Geöffnetes SANE-Gerät mit Hilfsfunktionen."""

    def __init__(self, device: str):
        init()
        with LOCK:
            self.dev = sane.open(device)
        self.device = device
        self.options = self._describe()
        self.sensors = [o for o in self.options
                        if o["cap"] & CAP_HARD_SELECT and o["type"] in ("bool", "int") and o["name"]]

    def close(self):
        with LOCK:
            try:
                self.dev.close()
            except Exception:  # noqa: BLE001
                pass

    def _describe(self) -> list[dict]:
        with LOCK:
            raw = self.dev.get_options()
        out = []
        for (idx, name, title, desc, typ, unit, size, cap, constraint) in raw:
            if not name and typ != 5:
                continue
            o = {"index": idx, "name": name or "", "title": title or "", "desc": desc or "",
                 "type": TYPE_NAMES.get(typ, str(typ)), "unit": unit, "cap": cap,
                 "active": not (cap & CAP_INACTIVE), "advanced": bool(cap & CAP_ADVANCED),
                 "sensor": bool(cap & CAP_HARD_SELECT)}
            if isinstance(constraint, tuple) and len(constraint) == 3:
                o["range"] = {"min": constraint[0], "max": constraint[1], "quant": constraint[2]}
            elif isinstance(constraint, list):
                o["choices"] = constraint
            if o["active"] and typ not in (4, 5):
                try:
                    o["value"] = self.get(name)
                except Exception:  # noqa: BLE001
                    o["value"] = None
            out.append(o)
        return out

    def get(self, name: str):
        with LOCK:
            return getattr(self.dev, name.replace("-", "_"))

    def read_sensors(self) -> dict:
        values = {}
        for o in self.sensors:
            try:
                values[o["name"]] = self.get(o["name"])
            except AttributeError:
                continue
        return values


def button_names(sensors: list[dict]) -> list[str]:
    return [o["name"] for o in sensors if o["type"] == "bool" and o["name"] not in STATE_SENSORS]

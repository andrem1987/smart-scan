"""Zugriff auf SANE: Geräteliste, Optionen, Sensoren/Tasten.

python-sane ist nicht threadsicher; alle Aufrufe laufen über ``LOCK``.
Gescannt wird mit ``scanimage`` in einem eigenen Prozess – dafür muss das
Geräte-Handle vorher geschlossen werden (siehe device.py).
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import threading
import time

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
DLL_CONF = "/etc/sane.d/dll.conf"


def restrict_backends():
    """SANE_BACKENDS=fujitsu,epjitsu → nur diese Backends laden.
    Spart Zeit und vermeidet Netzwerk-Backends (SNMP/mDNS), die beim Suchen hängen können."""
    wanted = [b.strip() for b in os.environ.get("SANE_BACKENDS", "").split(",") if b.strip()]
    if not wanted or not os.path.exists(DLL_CONF):
        return
    if not os.path.exists(DLL_CONF + ".orig"):
        shutil.copyfile(DLL_CONF, DLL_CONF + ".orig")
    with open(DLL_CONF, "w") as fh:
        fh.write("# von smart-scan geschrieben (SANE_BACKENDS)\n" + "\n".join(wanted) + "\n")
    d = "/etc/sane.d/dll.d"
    if os.path.isdir(d):   # Zusatz-Backends aus Paketen (z. B. hpaio) ebenfalls abschalten
        for f in os.listdir(d):
            if not f.endswith(".disabled"):
                os.rename(os.path.join(d, f), os.path.join(d, f + ".disabled"))
    log.info("SANE-Backends beschränkt auf: %s", ", ".join(wanted))


def init():
    global _initialized
    if not HAVE_SANE:
        raise RuntimeError("python3-sane ist nicht installiert")
    with LOCK:
        if not _initialized:
            ver = sane.init()
            log.info("SANE initialisiert: %s", ver)
            _initialized = True


def refresh_devices() -> list:
    """Geräteliste der Backends im Agent-Prozess neu einlesen (nur lokale Geräte, keine Netzwerksuche).
    Bereits geöffnete Geräte bleiben dabei offen."""
    with LOCK:
        t0 = time.time()
        devs = sane.get_devices(True)
        log.info("SANE-Geräteliste neu eingelesen (%.1f s): %s", time.time() - t0, ", ".join(d[0] for d in devs) or "–")
        return devs


def list_devices(timeout: float | None = None) -> list[dict]:
    """Geräteliste über ``scanimage`` in einem eigenen Prozess.

    Bewusst nicht per python-sane im Agent-Prozess: Einige Backends suchen dabei im
    Netzwerk (SNMP, mDNS) und können sehr lange oder dauerhaft blockieren – das würde den
    ganzen Agent lahmlegen. Ein Unterprozess lässt sich per Timeout abbrechen.
    Geräte, die der Agent gerade geöffnet hat, erscheinen hier evtl. nicht – das
    berücksichtigt die Erkennung in main.py.
    """
    timeout = timeout or float(os.environ.get("DISCOVERY_TIMEOUT", "60"))
    t0 = time.time()
    try:
        r = subprocess.run(["scanimage", "-f", "%d|%v|%m|%t%n"], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Gerätesuche nach {timeout:.0f} s abgebrochen – evtl. SANE_BACKENDS=fujitsu setzen") from exc
    devs = []
    for line in r.stdout.splitlines():
        parts = line.strip().split("|")
        if len(parts) >= 4 and parts[0]:
            devs.append({"name": parts[0], "vendor": parts[1], "model": parts[2], "type": parts[3]})
    dt = time.time() - t0
    if dt > 10:
        log.warning("Gerätesuche dauerte %.0f s – mit SANE_BACKENDS=fujitsu geht es schneller", dt)
    return devs


class NotInProcess(OSError):
    """Gerät ist für den Agent-Prozess unsichtbar („Invalid argument“), obwohl scanimage es findet."""


def _is_inval(exc: Exception) -> bool:
    return "invalid argument" in str(exc).lower()


class Handle:
    """Geöffnetes SANE-Gerät mit Hilfsfunktionen."""

    def __init__(self, device: str, retry: bool = True):
        init()
        with LOCK:
            try:
                self.dev = sane.open(device)
            except Exception as exc:  # noqa: BLE001
                if not _is_inval(exc):
                    raise
                if not retry:
                    raise NotInProcess(str(exc)) from exc
                # SANE-Backends (z. B. fujitsu) merken sich ihre Geräteliste vom ersten Öffnen im
                # Prozess → Liste einmal neu einlesen. Hilft nicht, wenn libusb das Gerät im
                # Container gar nicht mitbekommen hat – dann übernimmt der Hilfsprozess (backends.py).
                log.info("%s: im SANE-Prozess unbekannt (%s) – lese Geräteliste neu ein", device, exc)
                refresh_devices()
                try:
                    self.dev = sane.open(device)
                except Exception as exc2:  # noqa: BLE001
                    if _is_inval(exc2):
                        raise NotInProcess(str(exc2)) from exc2
                    raise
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
        self._index = {r[1]: r[0] for r in raw if r[1]}
        out = []
        for (idx, name, title, desc, typ, unit, size, cap, constraint) in raw:
            if not name and typ != 5:
                continue
            o = {"index": idx, "name": name or "", "title": title or "", "desc": desc or "",
                 "type": TYPE_NAMES.get(typ, str(typ)), "unit": unit, "cap": cap,
                 "active": not (cap & CAP_INACTIVE), "advanced": bool(cap & CAP_ADVANCED),
                 "sensor": bool(cap & CAP_HARD_SELECT)}
            if isinstance(constraint, tuple) and len(constraint) == 3:
                o["range"] = {"min": _plain(constraint[0]), "max": _plain(constraint[1]), "quant": _plain(constraint[2])}
            elif isinstance(constraint, list):
                o["choices"] = [_plain(c) for c in constraint]
            if o["active"] and typ not in (4, 5):
                try:
                    with LOCK:
                        o["value"] = _plain(self.dev.dev.get_option(idx))
                except Exception:  # noqa: BLE001
                    o["value"] = None
            out.append(o)
        return out

    def get(self, name: str):
        """Optionswert über die Optionsnummer lesen.

        Nicht per ``getattr(dev, name)``: python-sane liefert dann bei Optionen, die wie eine
        Methode heißen (z. B. die Fujitsu-Taste ``scan``), die Methode statt des Werts."""
        idx = self._index.get(name) if hasattr(self, "_index") else None
        with LOCK:
            raw = getattr(self.dev, "dev", None)
            if idx is not None and raw is not None:
                return _plain(raw.get_option(idx))
            return _plain(getattr(self.dev, name.replace("-", "_")))

    def read_sensors(self) -> dict:
        values = {}
        for o in self.sensors:
            try:
                values[o["name"]] = self.get(o["name"])
            except AttributeError:
                continue
        return values


def _plain(v):
    """Nur JSON-taugliche Werte weitergeben."""
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return str(v)


def button_names(sensors: list[dict]) -> list[str]:
    return [o["name"] for o in sensors if o["type"] == "bool" and o["name"] not in STATE_SENSORS]

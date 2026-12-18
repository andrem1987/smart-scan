"""SANE-Gerät in einem eigenen Prozess öffnen (Rückfall für „Invalid argument“).

Warum: libusb liest die USB-Geräteliste eines Prozesses nur einmal ein und hält sie danach über
Hotplug-Meldungen aktuell. Im Docker-Container (eigenes Netzwerk-Namespace) kommen diese Meldungen
nicht an. Ein Scanner, der nach dem Start des Agents eingeschaltet oder eingesteckt wurde, bleibt
für den Agent-Prozess deshalb unsichtbar – ``sane_open`` meldet „Invalid argument“ –, während ein
frisch gestartetes ``scanimage`` ihn findet. Ein frischer Hilfsprozess sieht ihn ebenso.

Protokoll: eine JSON-Zeile je Anfrage/Antwort über stdin/stdout.
  Start  → {"ok": true, "options": [...]}  oder {"ok": false, "error": "..."}
  {"op": "sensors"} → {"ok": true, "values": {...}}
  {"op": "close"}   → Prozess endet, Gerät wird freigegeben
"""
from __future__ import annotations

import json
import logging
import os
import select
import subprocess
import sys

log = logging.getLogger("smartscan.sane")


def _send(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def main():
    from . import sanebackend as sb
    device = sys.argv[1]
    try:
        h = sb.Handle(device, retry=False)
    except Exception as exc:  # noqa: BLE001
        _send({"ok": False, "error": str(exc)})
        return
    _send({"ok": True, "options": h.options})
    try:
        for line in sys.stdin:
            try:
                cmd = json.loads(line)
            except ValueError:
                continue
            if cmd.get("op") == "close":
                break
            try:
                if cmd.get("op") == "sensors":
                    _send({"ok": True, "values": h.read_sensors()})
                else:
                    _send({"ok": False, "error": "unbekannt"})
            except Exception as exc:  # noqa: BLE001
                _send({"ok": False, "error": str(exc)})
    finally:
        h.close()


class ProcHandle:
    """Wie ``sanebackend.Handle`` (options, sensors, read_sensors, close), aber im Hilfsprozess."""

    def __init__(self, device: str, timeout: float = 30):
        from . import sanebackend as sb
        self.device = device
        pkg_parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [pkg_parent, os.environ.get("PYTHONPATH")])))
        self.proc = subprocess.Popen([sys.executable, "-m", "smartscan_agent.sanehelper", device],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     text=True, bufsize=1, env=env)
        r = self._read(timeout)
        if not r.get("ok"):
            self.close()
            raise OSError(r.get("error") or "Hilfsprozess ohne Antwort")
        self.options = r["options"]
        self.sensors = [o for o in self.options
                        if o["cap"] & sb.CAP_HARD_SELECT and o["type"] in ("bool", "int") and o["name"]]

    def _read(self, timeout: float) -> dict:
        ready, _, _ = select.select([self.proc.stdout], [], [], timeout)
        if not ready:
            self.close()
            return {"ok": False, "error": f"Hilfsprozess antwortet nicht ({timeout:.0f} s)"}
        line = self.proc.stdout.readline()
        if not line:
            return {"ok": False, "error": "Hilfsprozess beendet"}
        try:
            return json.loads(line)
        except ValueError:
            return {"ok": False, "error": "ungültige Antwort"}

    def read_sensors(self) -> dict:
        if self.proc.poll() is not None:
            raise OSError("Hilfsprozess beendet")
        self.proc.stdin.write(json.dumps({"op": "sensors"}) + "\n")
        self.proc.stdin.flush()
        r = self._read(10)
        if not r.get("ok"):
            raise OSError(r.get("error") or "Sensoren nicht lesbar")
        return r["values"]

    def close(self):
        p = getattr(self, "proc", None)
        if not p or p.poll() is not None:
            return
        try:
            p.stdin.write(json.dumps({"op": "close"}) + "\n")
            p.stdin.flush()
            p.wait(5)
        except Exception:  # noqa: BLE001
            p.kill()
            try:
                p.wait(2)
            except Exception:  # noqa: BLE001
                pass


if __name__ == "__main__":
    main()

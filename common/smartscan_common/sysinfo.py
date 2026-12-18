"""Systeminformationen von Agent und Processor für System → Detailfenster.

Gemeldet wird alle 60 s an ``/api/worker/sysinfo``: feste Angaben (Gerät, CPU, Software …)
und aktuelle Werte (CPU-Last, Arbeitsspeicher, Temperatur, freier Platz …). Alles wird aus
/proc und /sys gelesen – im Container sind das bis auf das Betriebssystem die Werte des Hosts.
"""
from __future__ import annotations

import ipaddress
import logging
import os
import platform
import shutil
import socket
import subprocess
import threading
import time

log = logging.getLogger("smartscan.sysinfo")
INTERVAL = 60
STARTED = time.time()


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def run_version(cmd: list[str], timeout: float = 10) -> str:
    """Erste Zeile der Ausgabe eines Kommandos (z. B. „tesseract --version“), sonst ''."""
    if not shutil.which(cmd[0]):
        return ""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return ""
    out = (r.stdout or r.stderr or "").strip()
    return out.splitlines()[0].strip() if out else ""


# ----------------------------------------------------------- Netzwerk
def _ipv4_local() -> list[str]:
    """Eigene IPv4-Adressen aus /proc/net/fib_trie (ohne ip/ifconfig im Image)."""
    ips, prev = [], ""
    for line in _read("/proc/net/fib_trie").splitlines():
        s = line.strip()
        if s.startswith("/32 host LOCAL") and prev:
            ips.append(prev)
        prev = s.split()[-1] if s.startswith("|--") else ""
    return ips


def _ipv6_global() -> list[str]:
    ips = []
    for line in _read("/proc/net/if_inet6").splitlines():
        parts = line.split()
        if len(parts) >= 6 and parts[5] != "lo":
            try:
                a = ipaddress.IPv6Address(":".join(parts[0][i:i + 4] for i in range(0, 32, 4)))
            except ValueError:
                continue
            if not (a.is_link_local or a.is_loopback):
                ips.append(str(a))
    return ips


def is_docker_net(ip: str) -> bool:
    """Adressen aus Dockers Standardbereich (172.16.0.0/12) – im Container meist das interne Netz."""
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network("172.16.0.0/12")
    except ValueError:
        return False


def addresses() -> list[str]:
    seen, out = set(), []
    for ip in _ipv4_local() + _ipv6_global():
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if a.is_loopback or ip in seen:
            continue
        seen.add(ip)
        out.append(ip)
    return out


# ----------------------------------------------------------- Hardware
def _cpu_model() -> str:
    info = _read("/proc/cpuinfo")
    for key in ("model name", "Model", "Hardware", "Processor", "cpu model"):
        for line in info.splitlines():
            if line.split(":")[0].strip() == key and ":" in line:
                return line.split(":", 1)[1].strip()
    return platform.processor() or ""


def _device_model() -> str:
    for p in ("/proc/device-tree/model", "/sys/firmware/devicetree/base/model"):
        m = _read(p).strip("\x00 \n")
        if m:
            return m
    vendor = _read("/sys/class/dmi/id/sys_vendor").strip()
    product = _read("/sys/class/dmi/id/product_name").strip()
    junk = {"", "To Be Filled By O.E.M.", "System Product Name", "Default string"}
    parts = [x for x in (vendor, product) if x not in junk]
    return " ".join(parts)


def _os_name() -> str:
    for line in _read("/etc/os-release").splitlines():
        if line.startswith("PRETTY_NAME="):
            return line.split("=", 1)[1].strip().strip('"')
    return platform.system()


def _meminfo() -> dict:
    out = {}
    for line in _read("/proc/meminfo").splitlines():
        k, _, v = line.partition(":")
        if v.strip().endswith("kB"):
            out[k] = int(v.split()[0]) * 1024
    return out


_cpu_prev: tuple[int, int] | None = None


def _cpu_percent() -> float | None:
    """CPU-Auslastung seit dem letzten Aufruf (aus /proc/stat)."""
    global _cpu_prev
    line = _read("/proc/stat").splitlines()[:1]
    if not line or not line[0].startswith("cpu "):
        return None
    vals = [int(x) for x in line[0].split()[1:]]
    idle, total = vals[3] + (vals[4] if len(vals) > 4 else 0), sum(vals)
    prev, _cpu_prev = _cpu_prev, (idle, total)
    if not prev or total == prev[1]:
        return None
    return round(100 * (1 - (idle - prev[0]) / (total - prev[1])), 1)


def _temperature() -> float | None:
    base = "/sys/class/thermal"
    try:
        zones = sorted(z for z in os.listdir(base) if z.startswith("thermal_zone"))
    except OSError:
        return None
    best = None
    for z in zones:
        t = _read(f"{base}/{z}/temp").strip()
        if not t.lstrip("-").isdigit():
            continue
        kind = _read(f"{base}/{z}/type").strip().lower()
        val = int(t) / 1000
        if any(k in kind for k in ("cpu", "soc", "x86_pkg", "k10")):
            return round(val, 1)
        best = best if best is not None else round(val, 1)
    return best


THROTTLE_BITS = {0: "Unterspannung", 1: "Takt begrenzt", 2: "gedrosselt", 3: "Temperaturgrenze"}


def _throttled() -> dict | None:
    """Raspberry Pi: aktueller und bisheriger Drossel-Zustand (wie „vcgencmd get_throttled“)."""
    for p in ("/sys/devices/platform/soc/soc:firmware/get_throttled",
              "/sys/devices/platform/soc/soc:firmware/raspberrypi-hwmon/get_throttled"):
        raw = _read(p).strip()
        if raw:
            try:
                v = int(raw, 16)
            except ValueError:
                continue
            return {"now": [t for b, t in THROTTLE_BITS.items() if v & (1 << b)],
                    "since_boot": [t for b, t in THROTTLE_BITS.items() if v & (1 << (b + 16))]}
    return None


# ----------------------------------------------------------- Bericht
_static: dict | None = None


def static_info(software: dict | None = None) -> dict:
    global _static
    if _static is None:
        mem = _meminfo()
        _static = {
            "hostname": socket.gethostname(),
            "container": os.path.exists("/.dockerenv") or "docker" in _read("/proc/1/cgroup"),
            "model": _device_model(),
            "cpu": _cpu_model(),
            "cores": os.cpu_count() or 0,
            "arch": platform.machine(),
            "kernel": platform.release(),
            "os": _os_name(),
            "python": platform.python_version(),
            "mem_total": mem.get("MemTotal"),
        }
    out = dict(_static, software=software or {})
    host_ip = os.environ.get("HOST_IP", "").strip()
    if host_ip:
        out["host_ip"] = host_ip
    return out


def dynamic_info(disk_path: str | None = None) -> dict:
    mem = _meminfo()
    out = {"at": time.time(), "cpu_pct": _cpu_percent(), "process_uptime": int(time.time() - STARTED),
           "mem_total": mem.get("MemTotal"), "mem_available": mem.get("MemAvailable"),
           "ips": addresses(), "temp_c": _temperature(), "throttled": _throttled()}
    try:
        out["load"] = [round(x, 2) for x in os.getloadavg()]
    except OSError:
        out["load"] = None
    up = _read("/proc/uptime").split()
    out["host_uptime"] = int(float(up[0])) if up else None
    if disk_path:
        try:
            du = shutil.disk_usage(disk_path)
            out["disk"] = {"path": disk_path, "total": du.total, "free": du.free}
        except OSError:
            pass
    return out


def collect(software: dict | None = None, disk_path: str | None = None) -> dict:
    return {**static_info(software), **dynamic_info(disk_path)}


def start_reporter(client, software_fn=None, disk_path: str | None = None, stop: threading.Event | None = None,
                   interval: float = INTERVAL):
    """Hintergrund-Thread: meldet die Systeminfos sofort und dann jede Minute an den Controller.

    ``software_fn`` liefert die Software-Versionen; sie wird einmal im Thread aufgerufen
    (Kommandos wie „tesseract --version“ sollen den Start nicht verzögern)."""
    stop = stop or threading.Event()

    def loop():
        software = {}
        try:
            software = software_fn() if software_fn else {}
        except Exception as exc:  # noqa: BLE001
            log.debug("Software-Versionen nicht ermittelbar: %s", exc)
        _cpu_percent()      # Startwert, damit der erste Bericht schon eine Auslastung hat
        stop.wait(2)
        while not stop.is_set():
            try:
                client.request("POST", "/api/worker/sysinfo", json={"sysinfo": collect(software, disk_path)}, timeout=10)
            except Exception as exc:  # noqa: BLE001
                log.debug("Systeminfos nicht gesendet: %s", exc)
            stop.wait(interval)

    t = threading.Thread(target=loop, daemon=True, name="sysinfo")
    t.start()
    return t

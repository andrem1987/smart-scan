"""Eingebauter Scanner-Simulator: ein Agent im Controller-Prozess mit simuliertem fi-6130.

Damit lassen sich Profile, Tasten, Jobs, Prüfen, Integrationen … ohne echten Scanner und
ohne eigenen Agent-Container testen. Der Simulator spricht über HTTP mit dem eigenen
Controller – genau wie ein echter Agent – und meldet sich unter System als Agent „Simulator“.
Ein- und ausschalten unter System → Agents (nur Admins); Einstellungen in KV „simulator“.
"""
from __future__ import annotations

import json
import logging
import os
import threading

from . import config, db
from .db import KV, Scanner

log = logging.getLogger("smartscan.simulator")
AGENT_ID = "simulator"
NODE_ID = f"agent:{AGENT_ID}"
DEFAULTS = {"enabled": False, "stack": "gemischt", "sheets": 3, "port": 8080}

_lock = threading.Lock()
_agent = None
_settings: dict = dict(DEFAULTS)


def available() -> tuple[bool, str]:
    try:
        from smartscan_agent import simpages  # noqa: F401
        from smartscan_agent.main import Agent  # noqa: F401
        return True, ""
    except Exception as exc:  # noqa: BLE001
        return False, f"Agent-Code nicht gefunden ({exc})"


def load(s) -> dict:
    kv = s.get(KV, "simulator")
    try:
        data = json.loads(kv.value) if kv and kv.value else {}
    except ValueError:
        data = {}
    return {**DEFAULTS, **data}


def save(s, data: dict) -> dict:
    global _settings
    cur = {**load(s), **{k: v for k, v in data.items() if k in DEFAULTS}}
    s.merge(KV(key="simulator", value=json.dumps(cur)))
    s.commit()
    _settings = cur
    return cur


def hidden(s) -> bool:
    """Simulator aus → Agent und Scanner „Simulator“ ausblenden (nicht löschen, Einstellungen bleiben)."""
    return not load(s).get("enabled")


def hidden_scanner_ids(s) -> list[int]:
    if not hidden(s):
        return []
    return [sc.id for sc in s.query(Scanner).filter_by(agent_id=NODE_ID)]


def delete_scanner(s) -> int:
    """Scanner „Simulator“ endgültig löschen – samt Kacheln auf allen Übersichten und Profil-Freigaben."""
    from .db import Profile
    ids = {sc.id for sc in s.query(Scanner).filter_by(agent_id=NODE_ID)}
    if not ids:
        return 0
    for kv in s.query(KV).filter(KV.key.like("dashboard%")):
        try:
            tiles = json.loads(kv.value or "[]")
        except ValueError:
            continue
        keep = [t for t in tiles if int((t.get("config") or {}).get("scanner_id") or 0) not in ids]
        if len(keep) != len(tiles):
            kv.value = json.dumps(keep)
    for p in s.query(Profile):
        if any(int(x) in ids for x in (p.scanner_ids or [])):
            p.scanner_ids = [x for x in p.scanner_ids if int(x) not in ids]
    s.query(Scanner).filter(Scanner.id.in_(ids)).delete(synchronize_session=False)
    db.bump_config_version(s)
    s.commit()
    return len(ids)


def running() -> bool:
    return _agent is not None


def start(port: int | None = None):
    """Simulator-Agent starten (idempotent). port: eigener HTTP-Port des Controllers."""
    global _agent
    ok, why = available()
    if not ok:
        log.warning("Scanner-Simulator nicht verfügbar: %s", why)
        return
    with _lock:
        if _agent is not None:
            return
        from smartscan_agent.backends import SimBackend
        from smartscan_agent.main import Agent
        port = int(port or _settings.get("port") or 8080)
        spool = os.path.join(config.DATA_DIR, "simulator")
        env = {"AGENT_NAME": "Simulator", "AGENT_ID": AGENT_ID, "SPOOL_DIR": spool,
               "CONTROLLER_URL": f"http://127.0.0.1:{port}", "NODE_TOKEN": config.NODE_TOKEN,
               "POLL_INTERVAL": "1", "DISCOVERY_INTERVAL": "30", "SCAN_FORMAT": "png"}
        agent = Agent(env=env, backend=SimBackend(settings=lambda: _settings))
        threading.Thread(target=agent.run, daemon=True, name="simulator").start()
        _agent = agent
        log.info("Scanner-Simulator gestartet (Controller-Port %s)", port)


def stop():
    global _agent
    with _lock:
        if _agent is not None:
            _agent.stop()
            _agent = None
            log.info("Scanner-Simulator gestoppt")


def ensure_scanner(s, profile_id: int | None = None) -> Scanner:
    """Scanner „Simulator“ anlegen, falls es für das simulierte Gerät noch keinen gibt."""
    from smartscan_agent.backends import SIM_DEVICE
    sc = s.query(Scanner).filter_by(agent_id=NODE_ID, device=SIM_DEVICE["name"]).first()
    if sc:
        return sc
    sc = Scanner(name="Simulator", agent_id=NODE_ID, device=SIM_DEVICE["name"], vendor=SIM_DEVICE["vendor"],
                 model=SIM_DEVICE["model"], buttons=[], paper_trigger={}, overrides={}, default_profile_id=profile_id)
    s.add(sc)
    db.bump_config_version(s)
    s.commit()
    return sc


def boot():
    """Beim Start des Controllers: Simulator wieder starten, wenn er eingeschaltet war."""
    global _settings
    with db.SessionLocal() as s:
        _settings = load(s)
    if _settings.get("enabled"):
        start(int(os.environ.get("SIMULATOR_PORT") or _settings.get("port") or 8080))

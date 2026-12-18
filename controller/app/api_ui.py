"""API für die Weboberfläche."""
from __future__ import annotations

import os
import shutil
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import func, select, true
from sqlalchemy.orm import Session

from smartscan_common import VERSION, naming
from smartscan_common import targets as tmod
from smartscan_common.sysinfo import is_docker_net

from . import benchmark, config, db, nodelog
import json

from . import integrations as ireg
from .db import KV, Integration, Job, Node, Page, Profile, Scanner, Target, utcnow
from .events import bus
from .profiles import DEFAULT_SETTINGS, PAPER_SIZES, normalize, presets
from .security import mask_target_config, reveal_target_config, store_target_config
from .users import Viewer, current_user, require_admin
from .services import (ACTIVE_STATES, FINAL_STATES, add_event, agent_job_payload, agent_label, create_job, job_dir,
                       job_summary, node_online, push_command, running_per_worker, scanner_status, sorted_workers,
                       update_job)

router = APIRouter(prefix="/api", tags=["ui"], dependencies=[Depends(current_user)])
ADMIN = [Depends(require_admin)]   # für Endpunkte, die nur Admins nutzen dürfen


@router.get("/events")
async def events(viewer: Viewer = Depends(current_user)):
    return StreamingResponse(bus.stream(viewer), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ----------------------------------------------------------------- Status
def node_ip(n: Node) -> tuple[str, str]:
    """Anzeige-IP eines Agents/Processors und ggf. ein Hinweis dazu.

    Vorrang: HOST_IP aus der compose.yml → vom Controller gesehene Adresse → eigene Adressen des
    Geräts. Adressen aus dem Docker-internen Netz (172.16.0.0/12) nur, wenn es nichts anderes gibt."""
    info = n.info or {}
    sysi = info.get("sys") or {}
    if sysi.get("host_ip"):
        return sysi["host_ip"], ""
    seen = info.get("ip_seen") or ""
    if seen and not is_docker_net(seen) and seen not in ("127.0.0.1", "::1"):
        return seen, ""
    own = [ip for ip in sysi.get("ips") or [] if not is_docker_net(ip)]
    if own:
        return own[0], ""
    if seen in ("127.0.0.1", "::1"):
        return "", "im Controller"
    return seen, ("Docker-intern" if seen else "")


def _node_dict(n: Node) -> dict:
    ip, ip_note = node_ip(n)
    return {"ip": ip, "ip_note": ip_note, "id": n.id, "kind": n.kind, "name": n.name, "label": (n.info or {}).get("label") or "",
            "display": agent_label(n), "version": n.version, "hostname": n.hostname,
            "online": node_online(n), "last_seen": n.last_seen.isoformat(),
            "devices": (n.info or {}).get("devices", []), "states": (n.info or {}).get("states", {}),
            "busy": (n.info or {}).get("busy"), "slots": (n.info or {}).get("slots")}


def _scanner_dict(sc: Scanner, agents: dict[str, Node]) -> dict:
    agent = agents.get(sc.agent_id)
    return {"id": sc.id, "name": sc.name, "agent_id": sc.agent_id,
            "agent_name": agent_label(agent) if agent else sc.agent_id,
            "device": sc.device, "vendor": sc.vendor, "model": sc.model, "enabled": sc.enabled,
            "buttons": sc.buttons or [], "paper_trigger": sc.paper_trigger or {}, "overrides": sc.overrides or {},
            "default_profile_id": sc.default_profile_id, "status": scanner_status(sc, agent, agents),
            "fn_display": (((agent.info or {}).get("states") or {}).get(sc.device) or {}).get("function") if agent else None}


def _sim_hidden(s) -> str | None:
    """Node-ID des eingebauten Simulators, solange er ausgeschaltet ist (dann ausgeblendet)."""
    from . import simulator
    return simulator.NODE_ID if simulator.hidden(s) else None


@router.get("/status")
def status(viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    hide = _sim_hidden(s)
    nodes = [n for n in s.scalars(select(Node)).all() if n.id != hide]
    agents = {n.id: n for n in nodes if n.kind == "agent"}
    counts = dict(s.execute(select(Job.state, func.count()).where(Job.state.in_(ACTIVE_STATES)).group_by(Job.state)).all())
    agent_dicts = [_node_dict(n) for n in nodes if n.kind == "agent"]
    # Gleich benannte Agents markieren (z. B. zwei Pis mit Hostname „raspberrypi“)
    names = [a["display"] for a in agent_dicts]
    for a in agent_dicts:
        a["duplicate_name"] = names.count(a["display"]) > 1
    running = running_per_worker(s)
    workers = []
    for i, n in enumerate(sorted_workers(s, [n for n in nodes if n.kind == "worker"])):
        workers.append({**_node_dict(n), "prio": i + 1, "running": running.get(n.name, 0),
                        "ocr_jobs": (n.info or {}).get("ocr_jobs"),
                        "benchmark": "benchmark" in ((n.info or {}).get("features") or [])})
    for a in agent_dicts:
        a["scanners"] = sum(1 for sc in s.scalars(select(Scanner).where(Scanner.agent_id == a["id"])))
    return {
        "version": VERSION,
        "agents": agent_dicts,
        "workers": workers,
        "scanners": [_scanner_dict(sc, agents) for sc in s.scalars(select(Scanner).order_by(Scanner.name))
                     if sc.agent_id != hide and viewer.can_use_scanner(sc.id)],
        "hidden_scanners": [sc.id for sc in s.scalars(select(Scanner).where(Scanner.agent_id == hide))] if hide else [],
        "queue": counts,
    }


# -------------------------------------------------------------- Dashboard
TILE_TYPES = {"heading", "welcome", "scanner", "scanprofile", "progress", "recent_jobs", "services", "stats", "buttons",
              "integration"}


class DashboardIn(BaseModel):
    tiles: list[dict]


def _dash_key(viewer: Viewer) -> str:
    return f"dashboard:u{viewer.id}" if viewer.id else "dashboard"


@router.get("/dashboard")
def get_dashboard(viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    # Eigenes Dashboard je Benutzer; ohne eigenes: das bisherige gemeinsame als Vorlage
    kv = s.get(KV, _dash_key(viewer)) or s.get(KV, "dashboard")
    tiles = json.loads(kv.value) if kv and kv.value else None
    if tiles is not None and viewer.restricted:
        tiles = [t for t in tiles if _tile_allowed(t, viewer)]
    return {"tiles": tiles}


def _tile_allowed(t: dict, viewer: Viewer) -> bool:
    sid = (t.get("config") or {}).get("scanner_id")
    return sid in (None, "") or viewer.can_use_scanner(int(sid))


@router.put("/dashboard")
def put_dashboard(body: DashboardIn, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    tiles = []
    for t in body.tiles[:100]:
        if t.get("type") not in TILE_TYPES:
            raise HTTPException(400, f"Unbekannter Kacheltyp {t.get('type')}")
        w = max(1, min(4, int(t.get("w") or 1)))
        x = t.get("x")
        x = None if x in (None, "") else max(0, min(4 - w, int(x)))   # Startspalte im 4er-Raster
        cfg = t.get("config") or {}
        if t["type"] == "heading":   # Überschrift: immer ganze Zeile, Text begrenzt
            w, x = 4, 0
            cfg = {"text": str(cfg.get("text") or "")[:120], **({"color": cfg["color"]} if cfg.get("color") else {})}
        t["config"] = cfg
        tiles.append({"id": str(t.get("id") or ""), "type": t["type"], "w": w, "x": x, "config": t.get("config") or {}})
    if viewer.restricted:
        # Kacheln nicht (mehr) freigegebener Scanner: nicht anlegen, aber gespeicherte behalten –
        # bekommt der Benutzer den Scanner wieder, sind sie wieder da
        tiles = [t for t in tiles if _tile_allowed(t, viewer)]
        old = s.get(KV, _dash_key(viewer))
        tiles += [t for t in (json.loads(old.value) if old and old.value else []) if not _tile_allowed(t, viewer)]
    s.merge(KV(key=_dash_key(viewer), value=json.dumps(tiles)))
    s.commit()
    return {"ok": True}


@router.get("/setup-info", dependencies=ADMIN)
def setup_info():
    return {"node_token": config.NODE_TOKEN, "version": VERSION}


# ----------------------------------------------------------------- Agents
class NodePatch(BaseModel):
    label: str = ""


@router.patch("/nodes/{node_id:path}", dependencies=ADMIN)
def patch_node(node_id: str, body: NodePatch, s: Session = Depends(db.get_session)):
    """Anzeigename/Standort eines Agents oder Workers (z. B. „Büro“, „Keller“)."""
    n = s.get(Node, node_id) or _404()
    n.info = {**(n.info or {}), "label": body.label.strip()[:80]}
    s.commit()
    return {"ok": True}


class MoveIn(BaseModel):
    agent_id: str
    device: str | None = None


@router.post("/scanners/{sid}/move", dependencies=ADMIN)
def move_scanner(sid: int, body: MoveIn, s: Session = Depends(db.get_session)):
    """Scanner samt Tastenbelegung an einen anderen Agent (anderen Pi) umziehen."""
    sc = s.get(Scanner, sid) or _404()
    device = body.device or sc.device
    if s.scalars(select(Scanner).where(Scanner.agent_id == body.agent_id, Scanner.device == device,
                                       Scanner.id != sid)).first():
        raise HTTPException(400, "An diesem Agent ist das Gerät bereits als anderer Scanner eingerichtet")
    sc.agent_id, sc.device = body.agent_id, device
    db.bump_config_version(s)
    s.commit()
    return {"ok": True}


class BenchmarkIn(BaseModel):
    node_ids: list[str]
    profile_id: int | None = None
    mode: str = "schnell"


@router.get("/benchmark", dependencies=ADMIN)
def get_benchmark():
    return {"benchmark": benchmark.public()}


@router.post("/benchmark", dependencies=ADMIN)
def start_benchmark(body: BenchmarkIn, s: Session = Depends(db.get_session)):
    workers = {n.id: n for n in s.scalars(select(Node).where(Node.kind == "worker"))}
    ids = [i for i in dict.fromkeys(body.node_ids) if i in workers and node_online(workers[i])
           and "benchmark" in ((workers[i].info or {}).get("features") or [])]
    if not ids:
        raise HTTPException(400, "Kein passender Processor online (Performance-Test braucht Processor ab dieser Version)")
    prof = s.get(Profile, body.profile_id) if body.profile_id else None
    settings = normalize(prof.settings if prof else {})
    settings["output"] = {**settings["output"], "targets": [], "formats": ["pdf"]}   # nur messen, nichts ablegen
    try:
        return {"benchmark": benchmark.start(ids, settings, body.mode, prof.name if prof else "Standard")}
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@router.delete("/benchmark", dependencies=ADMIN)
def cancel_benchmark(s: Session = Depends(db.get_session)):
    benchmark.cancel(s)
    return {"benchmark": benchmark.public()}


class OrderIn(BaseModel):
    ids: list[str]


@router.put("/workers/order", dependencies=ADMIN)
def put_worker_order(body: OrderIn, s: Session = Depends(db.get_session)):
    """Priorität der Processoren: oben in der Liste = bekommt Jobs zuerst."""
    known = {n.id for n in s.scalars(select(Node).where(Node.kind == "worker"))}
    ids = [i for i in dict.fromkeys(body.ids) if i in known]
    s.merge(KV(key="worker_order", value=json.dumps(ids)))
    s.commit()
    return {"ok": True}


@router.get("/nodes/{node_id:path}/sysinfo", dependencies=ADMIN)
def node_sysinfo(node_id: str, s: Session = Depends(db.get_session)):
    """Detailfenster unter System: Systeminfos (minütlich vom Gerät gemeldet) und Kennzahlen."""
    n = s.get(Node, node_id)
    if not n:
        raise HTTPException(404, "Unbekannt")
    info = n.info or {}
    out = {**_node_dict(n), "ip_seen": info.get("ip_seen") or "", "sys": info.get("sys") or None,
           "sys_at": info.get("sys_at")}
    if n.kind == "worker":
        today = datetime.combine(utcnow().date(), datetime.min.time())
        rows = s.execute(select(Job.created_at, Job.page_count)
                         .where(Job.worker == n.name, Job.state.in_(("done", "partial")))).all()
        out["stats"] = {"jobs_total": len(rows), "jobs_today": sum(1 for c, _ in rows if c and c >= today),
                        "pages_total": sum(p or 0 for _, p in rows)}
    else:
        out["scanners"] = [{"id": sc.id, "name": sc.name, "device": sc.device, "model": sc.model,
                            "vendor": sc.vendor, "enabled": sc.enabled}
                           for sc in s.scalars(select(Scanner).where(Scanner.agent_id == n.id))]
    return out


@router.get("/nodes/{node_id:path}/log", dependencies=ADMIN)
def node_log(node_id: str, limit: int = 500, format: str = "json"):
    lines = nodelog.tail(node_id, max(1, min(limit, 5000)))
    if format == "text":
        from datetime import datetime as _dt
        txt = "\n".join(f"{_dt.fromtimestamp(e['t']).strftime('%Y-%m-%d %H:%M:%S')} {e['level'].upper():7} {e['msg']}"
                         for e in lines)
        name = node_id.split(":", 1)[-1]
        return Response(txt + "\n", media_type="text/plain; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="smart-scan-{name}.log"'})
    return {"lines": lines}


@router.delete("/nodes/{node_id:path}/log", dependencies=ADMIN)
def clear_node_log(node_id: str):
    nodelog.clear(node_id)
    return {"ok": True}


@router.delete("/nodes/{node_id:path}", dependencies=ADMIN)
def delete_node(node_id: str, s: Session = Depends(db.get_session)):
    n = s.get(Node, node_id)
    users = [sc.name for sc in s.scalars(select(Scanner).where(Scanner.agent_id == node_id))]
    if users:
        raise HTTPException(400, f"An diesem Agent sind noch Scanner eingerichtet: {', '.join(users)} – "
                                 "zuerst umziehen oder entfernen")
    if n:
        s.delete(n)
        s.commit()
    nodelog.clear(node_id)
    return {"ok": True}


@router.post("/agents/{agent_id:path}/discover", dependencies=ADMIN)
def discover(agent_id: str):
    push_command(agent_id, {"type": "discover"})
    return {"ok": True}


class DescribeIn(BaseModel):
    device: str


@router.post("/agents/{agent_id:path}/describe", dependencies=ADMIN)
def describe(agent_id: str, body: DescribeIn):
    push_command(agent_id, {"type": "describe", "device": body.device})
    return {"ok": True}


class SimulatorIn(BaseModel):
    enabled: bool | None = None
    stack: str | None = None
    sheets: int | None = None


@router.get("/simulator", dependencies=ADMIN)
def get_simulator(s: Session = Depends(db.get_session)):
    from . import simulator
    ok, why = simulator.available()
    data = simulator.load(s)
    stacks = {}
    if ok:
        from smartscan_agent.simpages import STACKS
        stacks = STACKS
    sc = s.query(Scanner).filter_by(agent_id=simulator.NODE_ID).first()
    return {**data, "running": simulator.running(), "available": ok, "reason": why, "stacks": stacks,
            "agent_id": simulator.NODE_ID, "scanner_id": sc.id if sc else None}


@router.put("/simulator", dependencies=ADMIN)
def put_simulator(body: SimulatorIn, request: Request, s: Session = Depends(db.get_session)):
    from . import simulator
    ok, why = simulator.available()
    if body.enabled and not ok:
        raise HTTPException(400, f"Simulator nicht verfügbar: {why}")
    patch = {k: v for k, v in body.model_dump().items() if v is not None}
    if "sheets" in patch:
        patch["sheets"] = max(1, min(200, int(patch["sheets"])))
    if body.enabled:
        server = request.scope.get("server") or ("127.0.0.1", 8080)
        patch["port"] = int(server[1] or 8080)   # eigener Port – der Simulator spricht den Controller direkt an
    data = simulator.save(s, patch)
    if body.enabled is True:
        simulator.start(data["port"])
        first = s.query(Profile).filter(Profile.kind != "integration").order_by(Profile.id).first()
        if not first:   # frische Installation: ein Testprofil, damit sofort gescannt werden kann
            from .profiles import normalize
            first = Profile(name="Simulator-Test", description="Vom Scanner-Simulator angelegt – frei änderbar",
                            settings=normalize({"scan": {"color": "auto", "duplex": "auto"},
                                                "output": {"filename": "{date}_{time}_{n}"}}))
            s.add(first)
            s.flush()
        sc = simulator.ensure_scanner(s, first.id)
        if not sc.buttons:   # Scan-Taste → Profil, damit auch Tastenscans getestet werden können
            sc.buttons = [{"button": "scan", "function": None, "profile_id": sc.default_profile_id or first.id}]
            db.bump_config_version(s)
            s.commit()
    elif body.enabled is False:
        simulator.stop()
    if body.enabled is not None:
        from .events import bus
        bus.publish("status", {"simulator": body.enabled})   # Agent/Scanner/Kacheln ein- bzw. ausblenden
    return get_simulator(s)


@router.delete("/simulator/scanner", dependencies=ADMIN)
def delete_simulator_scanner(s: Session = Depends(db.get_session)):
    """Scanner „Simulator“ samt Kacheln löschen (der Agent bleibt, nur ausgeblendet)."""
    from . import simulator
    if simulator.running():
        raise HTTPException(409, "Erst den Simulator ausschalten")
    n = simulator.delete_scanner(s)
    from .events import bus
    bus.publish("status", {"simulator": "deleted"})
    return get_simulator(s) | {"deleted": n}


class SimButtonIn(BaseModel):
    button: str = "scan"
    function: int | None = None


@router.post("/agents/{agent_id:path}/simulate-button", dependencies=ADMIN)
def simulate_button(agent_id: str, body: SimButtonIn):
    """Nur wirksam beim Simulator (eingebaut oder Agent mit SMARTSCAN_SIMULATE=1)."""
    push_command(agent_id, {"type": "sim_button", "button": body.button, "function": body.function})
    return {"ok": True}


@router.get("/agents/{agent_id:path}/options", dependencies=ADMIN)
def agent_options(agent_id: str, device: str, s: Session = Depends(db.get_session)):
    n = s.get(Node, agent_id)
    if not n:
        raise HTTPException(404)
    return (n.info or {}).get("options", {}).get(device) or {}


# --------------------------------------------------------------- Scanner
class ScannerIn(BaseModel):
    name: str
    agent_id: str
    device: str
    vendor: str = ""
    model: str = ""
    enabled: bool = True
    buttons: list[dict] = []
    paper_trigger: dict = {}
    overrides: dict = {}
    default_profile_id: int | None = None


def _validate_buttons(s: Session, buttons: list[dict]):
    seen = set()
    for b in buttons:
        if not b.get("button") or not b.get("profile_id"):
            raise HTTPException(400, "Jede Tastenbelegung braucht Taste und Profil")
        bp = s.get(Profile, int(b["profile_id"]))
        if not bp:
            raise HTTPException(400, f"Profil {b['profile_id']} existiert nicht")
        if (bp.kind or "standard") == "integration":
            raise HTTPException(400, f"„{bp.name}“ ist ein Integrationsprofil – das lässt sich keiner Taste zuweisen")
        if bp.owner_id is not None:
            raise HTTPException(400, f"„{bp.name}“ ist ein persönliches Profil – das lässt sich keiner Taste zuweisen")
        key = (b["button"], b.get("function"))
        if key in seen:
            raise HTTPException(400, f"Taste {b['button']} / Funktion {b.get('function')} ist doppelt belegt")
        seen.add(key)


def _validate_trigger(s: Session, body):
    for pid in [(body.paper_trigger or {}).get("profile_id"), body.default_profile_id]:
        if pid:
            p = s.get(Profile, int(pid))
            if p and (p.kind or "standard") == "integration":
                raise HTTPException(400, f"„{p.name}“ ist ein Integrationsprofil – nur über die Kachel nutzbar")
            if p and p.owner_id is not None:
                raise HTTPException(400, f"„{p.name}“ ist ein persönliches Profil – nur über Kachel oder „Jetzt scannen“ nutzbar")


@router.get("/scanners")
def list_scanners(viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    agents = {n.id: n for n in s.scalars(select(Node).where(Node.kind == "agent"))}
    hide = _sim_hidden(s)
    return [_scanner_dict(sc, agents) for sc in s.scalars(select(Scanner).order_by(Scanner.name))
            if sc.agent_id != hide and viewer.can_use_scanner(sc.id)]


@router.post("/scanners", dependencies=ADMIN)
def create_scanner(body: ScannerIn, s: Session = Depends(db.get_session)):
    _validate_buttons(s, body.buttons)
    _validate_trigger(s, body)
    if s.scalars(select(Scanner).where(Scanner.agent_id == body.agent_id, Scanner.device == body.device)).first():
        raise HTTPException(400, "Dieser Scanner ist bereits eingerichtet")
    sc = Scanner(**body.model_dump())
    s.add(sc)
    db.bump_config_version(s)
    s.commit()
    return {"id": sc.id}


@router.put("/scanners/{sid}", dependencies=ADMIN)
def update_scanner(sid: int, body: ScannerIn, s: Session = Depends(db.get_session)):
    sc = s.get(Scanner, sid) or _404()
    _validate_buttons(s, body.buttons)
    _validate_trigger(s, body)
    for k, v in body.model_dump().items():
        setattr(sc, k, v)
    db.bump_config_version(s)
    s.commit()
    return {"ok": True}


@router.delete("/scanners/{sid}", dependencies=ADMIN)
def delete_scanner(sid: int, s: Session = Depends(db.get_session)):
    sc = s.get(Scanner, sid) or _404()
    s.delete(sc)
    db.bump_config_version(s)
    s.commit()
    return {"ok": True}


def _404():
    raise HTTPException(404, "Nicht gefunden")


# --------------------------------------------------------------- Profile
class ProfileIn(BaseModel):
    name: str
    description: str = ""
    settings: dict = {}
    scanner_ids: list[int] = []
    kind: str = "standard"            # standard | integration
    integration_id: int | None = None


def _profile_dict(p: Profile, integ: Integration | None = None) -> dict:
    d = {"id": p.id, "name": p.name, "description": p.description, "settings": normalize(p.settings),
         "scanner_ids": p.scanner_ids or [], "updated_at": p.updated_at.isoformat(),
         "kind": p.kind or "standard", "integration_id": p.integration_id, "owner_id": p.owner_id}
    if integ is not None:
        d["integration"] = {"id": integ.id, "name": integ.name, "type": integ.type}
    return d


def profile_visible(p: Profile, viewer: Viewer) -> bool:
    """Integrations- und eigene Profile nur für den Besitzer. Gemeinsame Standardprofile: global (alle
    Scanner) für jeden, scannerspezifische nur, wenn der Benutzer einen dieser Scanner nutzen darf."""
    if (p.kind or "standard") == "integration" or p.owner_id is not None:
        return p.owner_id is not None and p.owner_id == viewer.id
    return not p.scanner_ids or not viewer.restricted or any(viewer.can_use_scanner(i) for i in p.scanner_ids)


def visible_profiles(s: Session, viewer: Viewer) -> list[Profile]:
    return [p for p in s.scalars(select(Profile).order_by(Profile.name)) if profile_visible(p, viewer)]


def _can_edit(p: Profile, viewer: Viewer) -> bool:
    if (p.kind or "standard") == "integration" or p.owner_id is not None:
        return p.owner_id == viewer.id
    return viewer.is_admin


@router.get("/profile-defaults")
def profile_defaults():
    return {"defaults": DEFAULT_SETTINGS, "presets": presets(), "paper_sizes": list(PAPER_SIZES) + ["auto"],
            "variables": [{"name": v, "desc": d, "group": g} for v, d, g in naming.VARIABLES]}


@router.get("/profiles")
def list_profiles(viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    integ = {i.id: i for i in s.scalars(select(Integration))}
    return [_profile_dict(p, integ.get(p.integration_id)) for p in visible_profiles(s, viewer)]


def _sample_vars(integ_type: str | None) -> dict:
    if not integ_type:
        return {}
    return {n: "beispiel" for n, _ in ireg.get(integ_type).variables}


def _check_profile(s: Session, body: ProfileIn, viewer: Viewer, owner_id: int | None = None) -> dict:
    """owner_id: Besitzer des Profils (eigenes Profil) – dann nur dessen Speicherziele; sonst nur gemeinsame."""
    try:
        settings = normalize(body.settings)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    extra = {}
    if body.kind == "integration":
        integ = s.get(Integration, body.integration_id or 0)
        if not integ or integ.user_id != viewer.id:
            raise HTTPException(400, "Bitte eine eigene Integration auswählen")
        extra = _sample_vars(integ.type)
        settings["output"]["targets"] = []   # Ablage übernimmt die Integration
    elif body.kind != "standard":
        raise HTTPException(400, "Unbekannte Profilart")
    else:
        settings.pop("integration", None)
    for t in settings["output"]["targets"]:
        tgt = s.get(Target, int(t.get("target_id") or 0))
        if not tgt or tgt.owner_id != owner_id:
            raise HTTPException(400, f"Speicherziel {t.get('target_id')} existiert nicht oder ist nicht verfügbar")
        try:
            naming.render(t.get("path") or "", now=utcnow(), profile="x", scanner="y", job="z")
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
    try:
        naming.render_basename(settings["output"]["filename"], now=utcnow(), profile="x", scanner="y", job="z",
                               extra=extra)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return settings


def _scoped_scanner_ids(new: list[int], old: list[int] | None, viewer: Viewer) -> list[int]:
    """Benutzer mit eingeschränktem Scanner-Zugriff wählen nur unter ihren Scannern; andere, schon
    eingetragene Scanner (die sie nicht sehen) bleiben erhalten."""
    if not viewer.restricted:
        return new
    return sorted({i for i in new if viewer.can_use_scanner(i)} | {i for i in (old or []) if not viewer.can_use_scanner(i)})


@router.post("/profiles")
def create_profile(body: ProfileIn, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    integ = body.kind == "integration"
    # Admins legen gemeinsame Standardprofile an, Benutzer eigene (nur für sie sichtbar)
    owner = viewer.id if (integ or not viewer.is_admin) else None
    settings = _check_profile(s, body, viewer, owner)
    p = Profile(name=body.name, description=body.description, settings=settings,
                scanner_ids=_scoped_scanner_ids(body.scanner_ids, [], viewer),
                kind=body.kind, integration_id=body.integration_id if integ else None, owner_id=owner)
    s.add(p)
    db.bump_config_version(s)
    s.commit()
    return {"id": p.id}


@router.put("/profiles/{pid}")
def update_profile(pid: int, body: ProfileIn, viewer: Viewer = Depends(current_user),
                   s: Session = Depends(db.get_session)):
    p = s.get(Profile, pid) or _404()
    if not _can_edit(p, viewer):
        raise HTTPException(403, "Keine Berechtigung für dieses Profil")
    if (p.kind or "standard") == "standard" and body.kind == "integration":
        # Standard → Integration: nur, wenn das Profil keiner Taste zugeordnet ist
        for sc in s.scalars(select(Scanner)):
            if any(int(b.get("profile_id") or 0) == p.id for b in sc.buttons or []) or \
                    int((sc.paper_trigger or {}).get("profile_id") or 0) == p.id:
                raise HTTPException(409, f"Das Profil ist am Scanner „{sc.name}“ einer Taste zugeordnet")
    # Besitz bleibt: eigene Profile bleiben eigene, gemeinsame bleiben gemeinsam
    owner = viewer.id if (body.kind == "integration" or p.owner_id is not None) else None
    p.settings = _check_profile(s, body, viewer, owner)
    p.name, p.description = body.name, body.description
    p.scanner_ids = _scoped_scanner_ids(body.scanner_ids, p.scanner_ids, viewer)
    p.kind = body.kind
    p.integration_id = body.integration_id if body.kind == "integration" else None
    p.owner_id = owner
    db.bump_config_version(s)
    s.commit()
    return {"ok": True}


@router.post("/profiles/{pid}/duplicate")
def duplicate_profile(pid: int, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    p = s.get(Profile, pid) or _404()
    if not _can_edit(p, viewer):
        raise HTTPException(403, "Keine Berechtigung für dieses Profil")
    st = {k: v for k, v in (p.settings or {}).items() if k != "preset"}   # Kopie ist keine Vorlage mehr
    c = Profile(name=f"{p.name} (Kopie)", description=p.description, settings=st, scanner_ids=p.scanner_ids,
                kind=p.kind or "standard", integration_id=p.integration_id, owner_id=p.owner_id)
    s.add(c)
    s.commit()
    return {"id": c.id}


# ----------------------------------------------------- Vorlagen einzeln
def _unique_name(s: Session, name: str, suffix: str) -> str:
    names = {n for (n,) in s.execute(select(Profile.name))}
    if name not in names:
        return name
    i = 1
    while True:
        cand = f"{name} ({suffix}{'' if i == 1 else ' ' + str(i)})"
        if cand not in names:
            return cand
        i += 1


@router.post("/presets/{key}", dependencies=ADMIN)
def add_preset(key: str, s: Session = Depends(db.get_session)):
    pr = next((x for x in presets() if x["key"] == key), None) or _404()
    p = Profile(name=_unique_name(s, pr["name"], "Vorlage"), description=pr["description"],
                settings=normalize(pr["settings"]), scanner_ids=[])
    s.add(p)
    db.bump_config_version(s)
    s.commit()
    return {"id": p.id, "name": p.name}


# ------------------------------------------------- Export / Import
EXPORT_FORMAT = "smart-scan-profiles"


@router.get("/profiles/export", dependencies=ADMIN)
def export_profiles(ids: str = "", s: Session = Depends(db.get_session)):
    """Profile als portable JSON-Datei. Speicherziele und Scanner werden über ihren Namen
    referenziert (keine IDs, keine Zugangsdaten), damit der Import auf einer anderen Installation passt."""
    sel = {int(x) for x in ids.split(",") if x.strip().isdigit()}
    targets = {t.id: t for t in s.scalars(select(Target).where(Target.owner_id.is_(None)))}
    scanners = {sc.id: sc for sc in s.scalars(select(Scanner))}
    out = []
    for p in s.scalars(select(Profile).order_by(Profile.name)):
        if (sel and p.id not in sel) or (p.kind or "standard") == "integration" or p.owner_id is not None:
            continue   # Integrations- und eigene Profile gehören einem Benutzer – nicht exportierbar
        st = normalize(p.settings)
        st["output"]["targets"] = [
            {"target": {"name": targets[int(t["target_id"])].name, "type": targets[int(t["target_id"])].type}, "path": t.get("path", "")}
            for t in st["output"]["targets"] if int(t.get("target_id") or 0) in targets]
        out.append({"name": p.name, "description": p.description, "settings": st,
                    "scanners": [scanners[i].name for i in (p.scanner_ids or []) if i in scanners]})
    data = {"format": EXPORT_FORMAT, "version": 1, "app_version": VERSION, "exported_at": utcnow().isoformat() + "Z",
            "profiles": out}
    fname = f"smart-scan-profile-{datetime.now().strftime('%Y%m%d-%H%M')}.json"
    return Response(json.dumps(data, ensure_ascii=False, indent=2), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"'})


class ImportIn(BaseModel):
    data: dict
    names: list[str] | None = None      # nur diese Profile (Name aus der Datei); None = alle
    conflict: str = "copy"              # copy = als Kopie anlegen | replace = gleichnamiges überschreiben | skip


@router.post("/profiles/import", dependencies=ADMIN)
def import_profiles(body: ImportIn, s: Session = Depends(db.get_session)):
    d = body.data
    if d.get("format") != EXPORT_FORMAT or not isinstance(d.get("profiles"), list):
        raise HTTPException(400, "Keine smart-scan-Profildatei")
    if int(d.get("version") or 0) > 1:
        raise HTTPException(400, "Die Datei stammt aus einer neueren smart-scan-Version")
    targets = list(s.scalars(select(Target).where(Target.owner_id.is_(None))))   # nur gemeinsame Ziele
    scanners = list(s.scalars(select(Scanner)))
    created, replaced, skipped, warnings = [], [], [], []
    for item in d["profiles"]:
        name = str(item.get("name") or "").strip()[:120]
        if not name or (body.names is not None and name not in body.names):
            continue
        st = dict(item.get("settings") or {})
        out = dict(st.get("output") or {})
        mapped = []
        for t in out.get("targets") or []:
            ref = t.get("target") or {}
            hit = next((x for x in targets if x.name == ref.get("name") and (not ref.get("type") or x.type == ref.get("type"))), None)
            if hit:
                mapped.append({"target_id": hit.id, "path": t.get("path", "")})
            else:
                warnings.append(f"„{name}“: Speicherziel „{ref.get('name')}“ gibt es hier nicht – Ablage entfernt")
        out["targets"] = mapped
        st["output"] = out
        sc_ids = []
        for sn in item.get("scanners") or []:
            hit = next((x for x in scanners if x.name == sn), None)
            if hit:
                sc_ids.append(hit.id)
            else:
                warnings.append(f"„{name}“: Scanner „{sn}“ gibt es hier nicht")
        if item.get("scanners") and not sc_ids:
            warnings.append(f"„{name}“: gilt jetzt für alle Scanner")
        try:
            settings = normalize(st)
            naming.render_basename(settings["output"]["filename"], now=utcnow(), profile="x", scanner="y", job="z")
        except ValueError as exc:
            warnings.append(f"„{name}“ übersprungen: {exc}")
            continue
        existing = s.scalars(select(Profile).where(Profile.name == name)).first()
        if existing and body.conflict == "skip":
            skipped.append(name)
            continue
        if existing and body.conflict == "replace":
            existing.description, existing.settings, existing.scanner_ids = str(item.get("description") or ""), settings, sc_ids
            replaced.append(name)
            continue
        new_name = _unique_name(s, name, "Import") if existing else name
        if settings.get("preset") and any((x.settings or {}).get("preset") == settings["preset"] for x in s.scalars(select(Profile))):
            settings.pop("preset")   # Vorlage ist schon vorhanden – Kopie zählt nicht als Vorlage
        s.add(Profile(name=new_name, description=str(item.get("description") or ""), settings=settings, scanner_ids=sc_ids))
        s.flush()
        created.append(new_name)
    if created or replaced:
        db.bump_config_version(s)
    s.commit()
    return {"created": created, "replaced": replaced, "skipped": skipped, "warnings": warnings}


@router.delete("/profiles/{pid}")
def delete_profile(pid: int, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    p = s.get(Profile, pid) or _404()
    if not _can_edit(p, viewer):
        raise HTTPException(403, "Keine Berechtigung für dieses Profil")
    users = [sc.name for sc in s.scalars(select(Scanner))
             if any(int(b.get("profile_id") or 0) == pid for b in sc.buttons or [])
             or (sc.paper_trigger or {}).get("profile_id") == pid]
    if users:
        raise HTTPException(400, f"Profil ist noch Tasten zugeordnet: {', '.join(users)}")
    s.delete(p)
    db.bump_config_version(s)
    s.commit()
    return {"ok": True}


# --------------------------------------------------------- Speicherziele
class TargetIn(BaseModel):
    name: str
    type: str
    config: dict = {}


class TargetTestIn(BaseModel):
    type: str
    config: dict = {}
    id: int | None = None


# Speicherziele: gemeinsame (owner_id None) verwalten Admins, eigene jeder Benutzer für sich.
# Der Typ „lokaler Ordner“ schreibt auf die Festplatte des Controllers – nur für Admins.
ADMIN_ONLY_TARGET_TYPES = {"local"}
MAX_USER_TARGETS = 20


def _target_owner(viewer: Viewer) -> int | None:
    return None if viewer.is_admin else viewer.id


def _own_target(s: Session, tid: int, viewer: Viewer) -> Target:
    t = s.get(Target, tid)
    if not t or t.owner_id != _target_owner(viewer):
        raise HTTPException(404, "Speicherziel nicht gefunden")
    return t


def _check_target_type(type_: str, viewer: Viewer):
    tmod.get(type_)
    if type_ in ADMIN_ONLY_TARGET_TYPES and not viewer.is_admin:
        raise HTTPException(403, "Diesen Speicherziel-Typ können nur Admins anlegen")


@router.get("/target-types")
def target_types(viewer: Viewer = Depends(current_user)):
    return [t for t in tmod.schema() if viewer.is_admin or t["type"] not in ADMIN_ONLY_TARGET_TYPES]


@router.get("/targets")
def list_targets(viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    owner = _target_owner(viewer)
    q = select(Target).where(Target.owner_id.is_(None) if owner is None else Target.owner_id == owner)
    return [{"id": t.id, "name": t.name, "type": t.type, "config": mask_target_config(t.type, t.config),
             "own": t.owner_id is not None} for t in s.scalars(q.order_by(Target.name))]


@router.post("/targets")
def create_target(body: TargetIn, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    _check_target_type(body.type, viewer)
    owner = _target_owner(viewer)
    if owner is not None and s.scalar(select(func.count()).select_from(Target).where(Target.owner_id == owner)) >= MAX_USER_TARGETS:
        raise HTTPException(409, f"Höchstens {MAX_USER_TARGETS} eigene Speicherziele")
    t = Target(name=body.name, type=body.type, config=store_target_config(body.type, body.config), owner_id=owner)
    s.add(t)
    s.commit()
    return {"id": t.id}


@router.put("/targets/{tid}")
def update_target(tid: int, body: TargetIn, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    t = _own_target(s, tid, viewer)
    _check_target_type(body.type, viewer)
    old = t.config if t.type == body.type else {}
    t.name, t.type, t.config = body.name, body.type, store_target_config(body.type, body.config, old)
    s.commit()
    return {"ok": True}


@router.delete("/targets/{tid}")
def delete_target(tid: int, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    t = _own_target(s, tid, viewer)
    users = [p.name for p in s.scalars(select(Profile))
             if any(int(x.get("target_id") or 0) == tid for x in (p.settings or {}).get("output", {}).get("targets", []))]
    if users:
        raise HTTPException(400, f"Ziel wird noch von Profilen verwendet: {', '.join(users)}")
    s.delete(t)
    s.commit()
    return {"ok": True}


@router.post("/targets/test")
def test_target(body: TargetTestIn, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    _check_target_type(body.type, viewer)
    old = {}
    if body.id:
        t = _own_target(s, body.id, viewer)     # gespeicherte Zugangsdaten nur für den Besitzer
        if t.type == body.type:
            old = t.config
    cfg = reveal_target_config(body.type, store_target_config(body.type, body.config, old))
    try:
        return {"ok": True, "message": tmod.get(body.type).test(cfg)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": f"{type(exc).__name__}: {exc}"}


# ------------------------------------------------------------------ Jobs
def job_filter(q, viewer: Viewer):
    """Jobs, die ein Benutzer sieht: Admins alle; sonst eigene und Tasten-Scans an erlaubten Scannern."""
    if viewer.is_admin:
        return q
    button = Job.user_id.is_(None)
    if viewer.restricted:
        button = button & (Job.scanner_id.is_(None) | Job.scanner_id.in_(sorted(viewer.scanners)))
    return q.where(button | (Job.user_id == viewer.id))


def _visible_job(s: Session, job_id: str, viewer: Viewer) -> Job:
    j = s.get(Job, job_id)
    if not j or not viewer.can_see_job(j.user_id, j.scanner_id):
        _404()
    return j


@router.get("/jobs")
def list_jobs(limit: int = 50, state: str | None = None, scanner_id: int | None = None,
              viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    q = job_filter(select(Job).order_by(Job.created_at.desc()).limit(min(limit, 500)), viewer)
    if state == "active":
        q = q.where(Job.state.in_(ACTIVE_STATES + ("delivering",)))
    elif state:
        q = q.where(Job.state == state)
    if scanner_id:
        q = q.where(Job.scanner_id == scanner_id)
    return [job_summary(j) for j in s.scalars(q)]


@router.get("/jobs/{job_id}")
def get_job(job_id: str, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    j = _visible_job(s, job_id, viewer)
    d = job_summary(j)
    d.update({
        "settings": j.settings, "scan_info": j.scan_info, "analysis": j.analysis, "files_purged": j.files_purged,
        "layout_dirty": bool((j.trigger or {}).get("layout_dirty")),
        "editable": _editable(j),
        "pages": [{"index": p.index, "side": p.side, "sheet": p.sheet, "override": p.override,
                   "rotate": p.rotate or 0, "position": p.position, "split_before": p.split_before,
                   "analysis": p.analysis,
                   "has_overlay": os.path.exists(os.path.join(job_dir(j.id), "preview", f"overlay_{p.index}.jpg")),
                   "has_thumb": os.path.exists(os.path.join(job_dir(j.id), "preview", f"thumb_{p.index}.jpg"))}
                  for p in j.pages],
        "events": [{"ts": e.ts.isoformat(), "level": e.level, "step": e.step, "message": e.message}
                   for e in j.events][-300:],
    })
    return d


class ScanIn(BaseModel):
    scanner_id: int
    profile_id: int
    integration_values: dict = {}   # Integrationsprofil: Auswahl aus der Kachel, z. B. {"correspondent": 3, "tags": [1, 5]}


@router.post("/scan")
def start_scan(body: ScanIn, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    sc = s.get(Scanner, body.scanner_id) or _404()
    p = s.get(Profile, body.profile_id) or _404()
    if not viewer.can_use_scanner(sc.id):
        raise HTTPException(403, "Kein Zugriff auf diesen Scanner")
    if not profile_visible(p, viewer):
        raise HTTPException(403, "Kein Zugriff auf dieses Profil")
    if p.scanner_ids and sc.id not in p.scanner_ids:
        raise HTTPException(409, f"Profil „{p.name}“ gilt nicht für Scanner „{sc.name}“")
    trigger = {}
    if (p.kind or "standard") == "integration":
        if p.owner_id != viewer.id:
            raise HTTPException(403, "Dieses Integrationsprofil gehört einem anderen Benutzer")
        integ = s.get(Integration, p.integration_id or 0)
        if not integ or integ.user_id != viewer.id:
            raise HTTPException(409, "Die Integration des Profils gibt es nicht mehr")
        values = ireg.resolve_values(integ, body.integration_values or {})
        trigger["integration"] = {"id": integ.id, "type": integ.type, "name": integ.name, "values": values}
    agent = s.get(Node, sc.agent_id)
    st = scanner_status(sc, agent)
    if st["state"] in ("off", "unknown", "moved"):
        raise HTTPException(409, f"Scanner nicht bereit: {st['label']}")
    if st["state"] == "busy":
        raise HTTPException(409, "Scanner scannt gerade")
    job = create_job(s, sc, p, source="web", trigger=trigger, user_id=viewer.id)
    if trigger.get("integration"):
        v = trigger["integration"]["values"]
        chosen = [f"{k}: {', '.join(x['names'])}" for k, x in v.items() if x["names"]]
        add_event(s, job, f"Integration „{trigger['integration']['name']}“" + (" – " + "; ".join(chosen) if chosen else ""),
                  step="create")
        s.commit()
    push_command(sc.agent_id, {"type": "scan", "job": agent_job_payload(job, sc, p)})
    update_job(s, job, message="Scan-Auftrag an Agent gesendet – bitte Papier einlegen", step="pending")
    return {"id": job.id}


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    j = _visible_job(s, job_id, viewer)
    if j.state in FINAL_STATES:
        return {"ok": True}
    sc = s.get(Scanner, j.scanner_id) if j.scanner_id else None
    if sc and j.state in ("pending", "scanning"):
        push_command(sc.agent_id, {"type": "cancel", "job_id": j.id})
    update_job(s, j, state="cancelled", message="Vom Benutzer abgebrochen", level="warning")
    return {"ok": True}


RUNNING_STATES = ("pending", "scanning", "uploading", "queued", "processing", "delivering")


def _editable(j: Job) -> bool:
    """Seiten bearbeiten geht bei jedem Job, der nicht läuft und dessen Rohdaten noch da sind."""
    return bool(j.pages) and not j.files_purged and j.state not in RUNNING_STATES


class ReprocessIn(BaseModel):
    reviewed: bool = False   # aus dem Seiten-Editor: Änderungen sind schon geprüft → danach ohne Prüfung ablegen


@router.post("/jobs/{job_id}/reprocess")
def reprocess(job_id: str, body: ReprocessIn | None = None, viewer: Viewer = Depends(current_user),
              s: Session = Depends(db.get_session)):
    j = _visible_job(s, job_id, viewer)
    if j.files_purged:
        raise HTTPException(410, "Rohdaten wurden bereits gelöscht")
    if j.state in RUNNING_STATES:
        raise HTTPException(409, "Job läuft noch")
    if not j.pages:
        raise HTTPException(400, "Job hat keine Seiten")
    # Aktuelle Profileinstellungen übernehmen (z. B. geänderte Schwellwerte)
    p = s.get(Profile, j.profile_id) if j.profile_id else None
    if p:
        j.settings = normalize(p.settings) | {"scan": j.settings.get("scan", {})}
    edited = bool((j.trigger or {}).get("layout_dirty"))
    if body and body.reviewed:
        j.trigger = dict(j.trigger or {}, review_ok=True)
    j.deliveries, j.error = [], ""
    who = viewer.username or "Benutzer"
    update_job(s, j, state="queued", step="queued", percent=0,
               message=f"Seiten bearbeitet von {who} – wird neu verarbeitet" if edited
               else "Neu eingereiht (erneute Verarbeitung)")
    return {"ok": True}


class LayoutPage(BaseModel):
    index: int
    rotate: int = 0
    position: int | None = None
    split_before: bool | None = None
    override: str | None = None


class LayoutIn(BaseModel):
    pages: list[LayoutPage]


@router.put("/jobs/{job_id}/layout")
def set_layout(job_id: str, body: LayoutIn, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    """Seiten bearbeiten (Prüfen vor dem Ablegen oder jeder fertige Job): Drehung, Reihenfolge,
    Dokumentgrenzen und behalten/entfernen je Seite. Wirksam erst mit Freigabe bzw. Neu verarbeiten."""
    j = _visible_job(s, job_id, viewer)
    if j.state in RUNNING_STATES:
        raise HTTPException(409, "Job läuft gerade – bearbeiten geht erst danach")
    if j.files_purged:
        raise HTTPException(410, "Rohdaten wurden bereits gelöscht")
    by_index = {p.index: p for p in j.pages}
    for lp in body.pages:
        p = by_index.get(lp.index)
        if not p:
            continue
        if lp.rotate % 90:
            raise HTTPException(400, "Drehung nur in 90°-Schritten")
        if lp.override not in (None, "keep", "remove"):
            raise HTTPException(400, "override muss keep, remove oder null sein")
        p.rotate, p.position, p.split_before, p.override = lp.rotate % 360, lp.position, lp.split_before, lp.override
    j.trigger = dict(j.trigger or {}, layout_dirty=True)
    s.commit()
    return {"ok": True}


@router.post("/jobs/{job_id}/approve")
def approve(job_id: str, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    """Prüfung abschließen: ohne Änderungen sofort ablegen, sonst mit den Änderungen neu verarbeiten
    (danach wird ohne erneute Prüfung abgelegt)."""
    from . import delivery
    j = _visible_job(s, job_id, viewer)
    if j.state != "review":
        raise HTTPException(409, "Der Job wartet nicht auf eine Prüfung")
    trig = dict(j.trigger or {}, review_ok=True)
    if trig.get("layout_dirty"):
        if j.files_purged:
            raise HTTPException(410, "Rohdaten wurden bereits gelöscht")
        j.trigger = trig
        j.deliveries, j.error = [], ""
        update_job(s, j, state="queued", step="queued", percent=0,
                   message=f"Geprüft von {viewer.username or 'Benutzer'} – Änderungen werden übernommen")
        return {"ok": True, "reprocess": True}
    trig.pop("review_ok", None)
    j.trigger = trig
    has_sink = (j.settings or {}).get("output", {}).get("targets") or trig.get("integration")
    who = viewer.username or "Benutzer"
    if has_sink and j.documents:
        update_job(s, j, state="delivering", step="delivery", percent=0, message=f"Freigegeben von {who} – Ablage startet")
        delivery.enqueue(j.id)
    else:
        update_job(s, j, state="done", step="done", percent=100, message=f"Freigegeben von {who}")
    return {"ok": True, "reprocess": False}


@router.post("/jobs/{job_id}/redeliver")
def redeliver(job_id: str, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    """Ablage wiederholen, ohne neu zu verarbeiten. Bereits erfolgreich abgelegte Dateien werden
    übersprungen – es werden nur die Fehlschläge (und neu hinzugefügte Ziele) nachgeholt."""
    from . import delivery
    j = _visible_job(s, job_id, viewer)
    if j.state in ("pending", "scanning", "uploading", "queued", "processing", "delivering"):
        raise HTTPException(409, "Job läuft noch")
    if not j.documents:
        raise HTTPException(400, "Keine fertigen Dateien vorhanden – bitte erneut verarbeiten")
    p = s.get(Profile, j.profile_id) if j.profile_id else None
    if p:   # aktuelle Ziele des Profils übernehmen (z. B. korrigierte Zugangsdaten, neues Ziel)
        j.settings = dict(j.settings or {}, output=dict((j.settings or {}).get("output", {}),
                                                          targets=normalize(p.settings)["output"]["targets"]))
    update_job(s, j, state="delivering", step="delivery", percent=0, error="", message="Ablage wird wiederholt")
    delivery.enqueue(j.id)
    return {"ok": True}


@router.delete("/jobs/{job_id}")
def delete_job(job_id: str, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    j = _visible_job(s, job_id, viewer)
    if j.state in ("scanning", "uploading", "processing", "delivering"):
        raise HTTPException(409, "Job läuft noch – zuerst abbrechen")
    s.delete(j)
    s.commit()
    shutil.rmtree(job_dir(job_id), ignore_errors=True)
    bus.publish("job_deleted", {"id": job_id})
    return {"ok": True}


def _file(path: str, media: str):
    if not os.path.exists(path):
        raise HTTPException(404)
    return FileResponse(path, media_type=media, headers={"Cache-Control": "private, max-age=300"})


@router.get("/jobs/{job_id}/pages/{index}/{kind}")
def page_image(job_id: str, index: int, kind: str, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    _visible_job(s, job_id, viewer)
    if kind in ("thumb", "overlay"):
        return _file(os.path.join(job_dir(job_id), "preview", f"{kind}_{index}.jpg"), "image/jpeg")
    if kind == "raw":
        p = s.scalars(select(Page).where(Page.job_id == job_id, Page.index == index)).first() or _404()
        path = os.path.join(job_dir(job_id), "raw", p.filename)
        if p.content_type == "image/tiff" and os.path.exists(path):
            # Browser zeigen kein TIFF an (SCAN_FORMAT=tiff, z. B. Pi 2) → als JPEG ausliefern
            import io
            from PIL import Image
            im = Image.open(path)
            im = im.convert("L" if im.mode in ("1", "L", "I;16") else "RGB")
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=85)
            return Response(buf.getvalue(), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})
        return _file(path, p.content_type)
    raise HTTPException(404)


@router.get("/jobs/{job_id}/documents/{n}")
def document(job_id: str, n: int, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    """Hauptdatei eines Dokuments (PDF, sonst erste Datei)."""
    j = _visible_job(s, job_id, viewer)
    doc = next((d for d in j.documents or [] if d.get("n") == n), None) or _404()
    files = doc.get("files") or []
    f = next((x for x in files if x.get("format") == "pdf"), files[0] if files else None)
    if f:
        return job_file(job_id, f["stored"], s)
    path = os.path.join(job_dir(job_id), "documents", f"doc_{n}.pdf")   # ältere Jobs
    if not os.path.exists(path):
        raise HTTPException(404)
    return FileResponse(path, media_type="application/pdf", filename=doc.get("filename") or f"scan_{n}.pdf")


@router.get("/jobs/{job_id}/files/{name}")
def job_file(job_id: str, name: str, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    name = os.path.basename(name)
    path = os.path.join(job_dir(job_id), "documents", name)
    if not os.path.exists(path):
        raise HTTPException(404)
    return FileResponse(path, media_type=tmod.mime(name), filename=name)


class NamingPreviewIn(BaseModel):
    template: str
    profile: str = "Profil"
    integration_type: str | None = None   # Integrationsprofil: deren Variablen mit Beispielwerten


@router.post("/naming/preview")
def naming_preview(body: NamingPreviewIn):
    """Dateinamen-Vorschau mit Beispielwerten (dieselbe Logik wie im Processor)."""
    sample = dict(now=datetime.now(), profile=body.profile or "Profil", scanner="Fujitsu Büro", job="1a2b3c4d",
                  pages=3, n=1, agent="Büro", source="button", button="scan", function=1, color="bw", dpi=300,
                  seq=42, title="Rechnung Nr 4711")
    if body.integration_type:
        examples = {"correspondent": "Stadtwerke", "document_type": "Rechnung", "tags": "Steuer 2026, Strom"}
        try:
            sample["extra"] = {n: examples.get(n, n) for n, _ in ireg.get(body.integration_type).variables}
        except ireg.IntegrationError:
            pass
    try:
        return {"ok": True, "basename": naming.render_basename(body.template, **sample),
                "page_example": naming.render_basename(body.template, **dict(sample, page=2))
                if naming.uses(body.template, "page") else None}
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}


@router.get("/stats")
def stats(s: Session = Depends(db.get_session)):
    """Statistik der letzten 30 Tage – aus der dauerhaften Tabelle job_stats (gelöschte Jobs zählen weiter mit)
    plus die gerade laufenden Jobs."""
    from .db import JobStat
    since = utcnow() - timedelta(days=30)
    rows = s.execute(select(JobStat.state, func.count(), func.sum(JobStat.page_count), func.sum(JobStat.pages_kept),
                            func.sum(JobStat.documents))
                     .where(JobStat.created_at >= since).group_by(JobStat.state)).all()
    jobs = {r[0]: r[1] for r in rows}
    finished = set(s.scalars(select(JobStat.job_id).where(JobStat.created_at >= since)))
    for state, cnt in s.execute(select(Job.state, func.count()).where(Job.created_at >= since, Job.state.in_(ACTIVE_STATES),
                                                                      Job.id.not_in(finished) if finished else true())
                                .group_by(Job.state)).all():
        jobs[state] = jobs.get(state, 0) + cnt
    return {"jobs": jobs, "pages_scanned": sum(r[2] or 0 for r in rows), "pages_kept": sum(r[3] or 0 for r in rows),
            "documents": sum(r[4] or 0 for r in rows)}

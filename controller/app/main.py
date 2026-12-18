from __future__ import annotations

import asyncio
import os
import re
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from . import benchmark, config, db
from .api_agent import router as agent_router
from .api_v1 import router as v1_router
from .auth import account as account_router
from .auth import admin as admin_router
from .auth import public as public_router
from .api_integrations import router as integrations_router
from .api_ui import router as ui_router
from .api_worker import router as worker_router
from .events import bus
from . import delivery
from .services import housekeeping_loop

STATIC = os.path.join(os.path.dirname(__file__), "static")


@asynccontextmanager
async def lifespan(app: FastAPI):
    config.ensure_secrets()
    db.init()
    bus.attach(asyncio.get_running_loop())
    threading.Thread(target=housekeeping_loop, daemon=True, name="housekeeping").start()
    from .api_integrations import sync_loop
    threading.Thread(target=sync_loop, daemon=True, name="integration-sync").start()
    delivery.start()   # Ablage in die Speicherziele übernimmt der Controller
    with db.SessionLocal() as s:
        benchmark.load_last(s)
        from .users import bootstrap
        bootstrap(s)               # erster Start: Admin aus ADMIN_USER/ADMIN_PASSWORD
        from .services import backfill_stats
        backfill_stats(s)          # Statistik: vorhandene Jobs einmalig übernehmen   # letztes Ergebnis des Performance-Tests wieder anzeigen
    from . import simulator
    simulator.boot()               # eingebauter Scanner-Simulator, falls eingeschaltet
    print(f"[smart-scan] Controller bereit. Admin-Benutzer: {config.ADMIN_USER}", flush=True)
    yield


app = FastAPI(title="smart-scan", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
app.include_router(public_router)
app.include_router(account_router)
app.include_router(admin_router)
app.include_router(integrations_router)
app.include_router(ui_router)
app.include_router(agent_router)
app.include_router(worker_router)
app.include_router(v1_router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.middleware("http")
async def _static_revalidate(request, call_next):
    """Statische Dateien immer beim Server nachfragen (ETag → meist 304). Sonst hält z. B. Safari
    eine alte app.js, während index.html schon neu ist – dann fehlen Funktionen."""
    resp = await call_next(request)
    if request.url.path.startswith("/static/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


def _asset_version() -> str:
    """Kurzer Hash über app.js/app.css – ändert sich mit jedem Update (Cache-Busting)."""
    import hashlib
    h = hashlib.sha1()
    for name in ("app.js", "app.css"):
        try:
            with open(os.path.join(STATIC, name), "rb") as fh:
                h.update(fh.read())
        except OSError:
            pass
    return h.hexdigest()[:10]


_INDEX: tuple[float, str] | None = None


@app.get("/")
def index():
    global _INDEX
    path = os.path.join(STATIC, "index.html")
    mtime = max(os.path.getmtime(os.path.join(STATIC, n)) for n in ("index.html", "app.js", "app.css"))
    if not _INDEX or _INDEX[0] != mtime:
        with open(path, encoding="utf-8") as fh:
            html = fh.read()
        v = _asset_version()
        html = re.sub(r'(/static/app\.(?:js|css))\?v=[\w.]+', rf"\1?v={v}", html)
        _INDEX = (mtime, html)
    return HTMLResponse(_INDEX[1], headers={"Cache-Control": "no-cache"})

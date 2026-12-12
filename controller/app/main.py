from __future__ import annotations

import asyncio
import os
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import benchmark, config, db
from .api_agent import router as agent_router
from .api_ui import public as public_router
from .api_ui import router as ui_router
from .api_worker import router as worker_router
from .events import bus
from . import delivery
from .services import housekeeping_loop

STATIC = os.path.join(os.path.dirname(__file__), "static")


@asynccontextmanager
async def lifespan(app: FastAPI):
    from .boot import step   # Fortschritt für den Ladebildschirm
    step("Datenbank vorbereiten")
    config.ensure_secrets()
    db.init()
    bus.attach(asyncio.get_running_loop())
    step("Dienste starten")
    threading.Thread(target=housekeeping_loop, daemon=True, name="housekeeping").start()
    delivery.start()   # Ablage in die Speicherziele übernimmt der Controller
    with db.SessionLocal() as s:
        benchmark.load_last(s)     # letztes Ergebnis des Performance-Tests wieder anzeigen
        from .services import backfill_stats
        backfill_stats(s)          # Statistik: vorhandene Jobs einmalig übernehmen
    print(f"[smart-scan] Controller bereit. Admin-Benutzer: {config.ADMIN_USER}", flush=True)
    yield


app = FastAPI(title="smart-scan", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
app.include_router(public_router)
app.include_router(ui_router)
app.include_router(agent_router)
app.include_router(worker_router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"), headers={"Cache-Control": "no-cache"})

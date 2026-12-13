"""Minimaler Paperless-ngx-Ersatz für Tests (nur die Endpunkte, die smart-scan nutzt).

Start: uvicorn tests.fake_paperless:app --port 8097   (Token: test-token)
"""
from __future__ import annotations

from fastapi import FastAPI, Form, Header, HTTPException, Request, Response, UploadFile

app = FastAPI()
TOKEN = "test-token"
DB = {
    "correspondents": [{"id": 1, "name": "Stadtwerke", "document_count": 12, "last_correspondence": "2026-11-02"},
                       {"id": 2, "name": "Finanzamt", "document_count": 4}],
    "document_types": [{"id": 1, "name": "Rechnung", "document_count": 30}, {"id": 2, "name": "Vertrag", "document_count": 5}],
    "tags": [{"id": 1, "name": "Steuer 2026", "color": "#a6cee3", "text_color": "#000000", "document_count": 8},
             {"id": 2, "name": "Inbox", "color": "#e31a1c", "text_color": "#ffffff", "is_inbox_tag": True, "document_count": 3}],
}
UPLOADS: list[dict] = []
MIN_VERSION: int | None = None     # gesetzt: Anfragen ohne/mit älterer API-Version → 406
V3 = False                         # wie Paperless-ngx 3.x: nur Version 9/10 (ohne Version = 10), API-Wurzel immer 406


@app.middleware("http")
async def _version(request: Request, call_next):
    import re
    from fastapi.responses import JSONResponse, HTMLResponse
    if request.url.path.startswith("/html/"):
        return HTMLResponse("<html><head><title>Anmelden – Authentik</title></head><body>Login</body></html>")
    m = re.search(r"version=(\d+)", request.headers.get("accept", ""))
    if V3 and request.url.path.startswith("/api/"):
        if request.url.path == "/api/" or (m and m.group(1) not in ("9", "10")):
            return JSONResponse({"detail": "Not Acceptable"}, status_code=406)
    if MIN_VERSION and request.url.path.startswith("/api/"):
        if not m or not (MIN_VERSION <= int(m.group(1)) <= 9):
            return JSONResponse({"detail": 'Ungültige Version im "Accept"-Header.'}, status_code=406)
    return await call_next(request)


def _auth(authorization: str):
    if authorization != f"Token {TOKEN}":
        raise HTTPException(401, "Invalid token")


def _hdr(resp: Response):
    resp.headers["X-Version"] = "2.13.5"
    resp.headers["X-Api-Version"] = "7"


@app.get("/api/")
def root(response: Response, authorization: str = Header("")):
    _auth(authorization)
    _hdr(response)
    return {"documents": "/api/documents/"}


@app.get("/api/ui_settings/")
def ui(response: Response, authorization: str = Header("")):
    _auth(authorization)
    _hdr(response)
    return {"user": {"id": 3, "username": "andre", "first_name": "André", "last_name": "H", "is_superuser": False}}


@app.get("/api/statistics/")
def stats(authorization: str = Header("")):
    _auth(authorization)
    return {"documents_total": 1234, "documents_inbox": 7, "character_count": 987654}


@app.get("/api/status/")
def status(authorization: str = Header("")):
    _auth(authorization)
    raise HTTPException(403, "Nur Admins")


def _list(kind):
    def f(authorization: str = Header(""), page_size: int = 25, ordering: str = ""):
        _auth(authorization)
        return {"count": len(DB[kind]), "next": None, "results": DB[kind]}
    return f


def _create(kind):
    async def f(request: Request, authorization: str = Header("")):
        _auth(authorization)
        data = await request.json()
        if any(o["name"].lower() == data["name"].lower() for o in DB[kind]):
            raise HTTPException(400, detail={"name": ["Objekt mit diesem Namen existiert bereits."]})
        o = {"id": max([x["id"] for x in DB[kind]] or [0]) + 1, "name": data["name"], "document_count": 0}
        if kind == "tags":
            o.update(color="#b2df8a", text_color="#000000")
        DB[kind].append(o)
        return Response(content=__import__("json").dumps(o), status_code=201, media_type="application/json")
    return f


for k in DB:
    app.get(f"/api/{k}/")(_list(k))
    app.post(f"/api/{k}/")(_create(k))


@app.post("/api/documents/post_document/")
async def post_document(request: Request, authorization: str = Header("")):
    _auth(authorization)
    form = await request.form()
    doc = form["document"]
    UPLOADS.append({"filename": doc.filename, "size": len(await doc.read()), "title": form.get("title"),
                    "correspondent": form.get("correspondent"), "document_type": form.get("document_type"),
                    "tags": form.getlist("tags")})
    return "8d7c2b6e-1111-2222-3333-444455556666"


@app.get("/_uploads")
def uploads():
    return UPLOADS

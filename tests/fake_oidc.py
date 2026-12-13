"""Minimaler OIDC-Provider (Keycloak-ähnlich) für Tests – meldet ohne Rückfrage den Benutzer FAKE_USER an.

Start: uvicorn tests.fake_oidc:app --port 8096
"""
from __future__ import annotations

import base64
import json
import os
import time
from urllib.parse import urlencode

from fastapi import FastAPI, Form, Request
from fastapi.responses import RedirectResponse

app = FastAPI()
ISS = "http://localhost:8096/realms/home"
CODES: dict[str, dict] = {}
USER = {"sub": "kc-1234", "preferred_username": os.environ.get("FAKE_USER", "bernd"), "name": "Bernd Beispiel",
        "email": "bernd@example.de"}
ROLES = os.environ.get("FAKE_ROLES", "smartscan-admin").split(",")


def _jwt(claims: dict) -> str:
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{enc({'alg': 'RS256', 'typ': 'JWT'})}.{enc(claims)}.c2lnbmF0dXI"


@app.get("/realms/home/.well-known/openid-configuration")
def disco():
    b = "http://localhost:8096/realms/home/protocol/openid-connect"
    return {"issuer": ISS, "authorization_endpoint": b + "/auth", "token_endpoint": b + "/token",
            "userinfo_endpoint": b + "/userinfo", "scopes_supported": ["openid", "profile", "email"]}


@app.get("/realms/home/protocol/openid-connect/auth")
def auth(redirect_uri: str, state: str, nonce: str, client_id: str, code_challenge: str = ""):
    code = f"code-{time.time()}"
    CODES[code] = {"nonce": nonce, "client_id": client_id}
    return RedirectResponse(redirect_uri + "?" + urlencode({"code": code, "state": state}), status_code=302)


@app.post("/realms/home/protocol/openid-connect/token")
def token(code: str = Form(...), client_id: str = Form(...), client_secret: str = Form(""), code_verifier: str = Form("")):
    c = CODES.pop(code)
    now = int(time.time())
    idt = {"iss": ISS, "aud": client_id, "exp": now + 300, "iat": now, "nonce": c["nonce"], **USER}
    at = {"iss": ISS, "exp": now + 300, "sub": USER["sub"], "resource_access": {client_id: {"roles": ROLES}},
          "realm_access": {"roles": ["offline_access"]}}
    return {"access_token": _jwt(at), "id_token": _jwt(idt), "token_type": "Bearer", "expires_in": 300}


@app.get("/realms/home/protocol/openid-connect/userinfo")
def userinfo():
    return USER

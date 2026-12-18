"""Anmeldung und Konten: Passwort + 2FA (TOTP), Passkeys (WebAuthn), OIDC (z. B. Keycloak),
eigenes Konto und Benutzerverwaltung für Admins."""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from urllib.parse import urlencode, urlparse

import requests
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from smartscan_common import VERSION

from . import config, db
from .db import KV, ApiKey, Integration, Passkey, Profile, Target, User, utcnow
from .security import MASK, decrypt, encrypt
from .users import (API_KEY_PREFIX, COOKIE, ROLES, Viewer, admin_count, current_user, hash_api_key, hash_password,
                    new_recovery_codes,
                    new_totp_secret, password_problem, qr_svg, require_admin, set_session, set_totp_secret, sign,
                    totp_secret, totp_uri, unsign, use_recovery_code, verify_password, verify_totp)

public = APIRouter(prefix="/api", tags=["auth"])
account = APIRouter(prefix="/api/account", tags=["account"])
admin = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


def _fail():
    time.sleep(0.6)   # bremst Durchprobieren
    raise HTTPException(401, "Benutzername oder Passwort falsch")


# ============================================================ Einstellungen
AUTH_DEFAULTS = {
    "local_login": True,          # Anmeldung mit Benutzername/Passwort
    "passkeys": True,
    "require_2fa": False,         # lokale Konten müssen 2FA einrichten
    "oidc": {"enabled": False, "label": "Keycloak", "issuer": "", "client_id": "", "client_secret": "",
             "scopes": "openid profile email", "username_claim": "preferred_username",
             "admin_claim": "resource_access.smartscan.roles", "admin_value": "smartscan-admin",
             "auto_create": True, "verify_tls": True},
}


def auth_settings(s) -> dict:
    kv = s.get(KV, "auth_settings")
    data = json.loads(kv.value) if kv and kv.value else {}
    out = {**AUTH_DEFAULTS, **{k: v for k, v in data.items() if k != "oidc"}}
    out["oidc"] = {**AUTH_DEFAULTS["oidc"], **(data.get("oidc") or {})}
    return out


@public.get("/auth/config")
def auth_config(s: Session = Depends(db.get_session)):
    st = auth_settings(s)
    o = st["oidc"]
    return {"local_login": st["local_login"], "passkeys": st["passkeys"],
            "oidc": {"enabled": bool(o["enabled"] and o["issuer"] and o["client_id"]), "label": o["label"] or "SSO"},
            "auth_disabled": config.AUTH_DISABLED, "version": VERSION}


# ================================================================== Login
class LoginIn(BaseModel):
    username: str
    password: str


@public.post("/login")
def login(body: LoginIn, response: Response, s: Session = Depends(db.get_session)):
    st = auth_settings(s)
    u = s.scalar(select(User).where(User.username == body.username.strip()))
    if not st["local_login"] and not (u and u.role == "admin"):
        raise HTTPException(403, "Anmeldung mit Passwort ist deaktiviert – bitte SSO oder Passkey verwenden")
    if not u or u.disabled or not u.password_hash or not verify_password(body.password, u.password_hash):
        _fail()
    if u.totp_enabled:
        # Zweiter Schritt: kurzlebiges, signiertes Ticket statt Sitzung
        return {"mfa": "totp", "ticket": sign({"uid": u.id, "v": u.session_version}, "mfa")}
    set_session(response, u, "password", s)
    return {"ok": True, "setup_2fa": bool(st["require_2fa"])}


class TotpLoginIn(BaseModel):
    ticket: str
    code: str


@public.post("/login/totp")
def login_totp(body: TotpLoginIn, response: Response, s: Session = Depends(db.get_session)):
    data = unsign(body.ticket, "mfa", 300)
    if not data:
        raise HTTPException(401, "Anmeldung abgelaufen – bitte erneut anmelden")
    u = s.get(User, data["uid"])
    if not u or u.disabled or u.session_version != data.get("v"):
        _fail()
    ok = verify_totp(totp_secret(u), body.code) or use_recovery_code(u, body.code)
    if not ok:
        time.sleep(0.6)
        raise HTTPException(401, "Code ungültig")
    set_session(response, u, "password+2fa", s)
    return {"ok": True}


@public.post("/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE)
    return {"ok": True}


@public.get("/me")
def me(viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    u = s.get(User, viewer.id) if viewer.id else None
    st = auth_settings(s)
    return {"user": viewer.username, "id": viewer.id, "role": viewer.role, "is_admin": viewer.is_admin,
            "display_name": (u.display_name if u else "") or viewer.username, "email": u.email if u else "",
            "auth_disabled": config.AUTH_DISABLED, "version": VERSION,
            "totp_enabled": bool(u and u.totp_enabled), "scanners_restricted": viewer.restricted,
            "needs_2fa_setup": bool(u and st["require_2fa"] and u.password_hash and not u.totp_enabled)}


# =============================================================== Passkeys
def _rp(request: Request) -> tuple[str, str]:
    """(RP-ID, Origin) – aus PUBLIC_URL oder der Anfrage (hinter Reverse-Proxy: X-Forwarded-*)."""
    base = config.PUBLIC_URL or str(request.base_url)
    u = urlparse(base)
    origin = f"{u.scheme}://{u.netloc}"
    return u.hostname or "localhost", origin


def _wa():
    import webauthn
    from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
    from webauthn.helpers import structs
    return webauthn, base64url_to_bytes, bytes_to_base64url, structs


@account.post("/passkeys/begin")
def passkey_register_begin(request: Request, response: Response, viewer: Viewer = Depends(current_user),
                           s: Session = Depends(db.get_session)):
    wa, b2b, b2s, st = _wa()
    u = s.get(User, viewer.id) or _no_user()
    rp_id, _ = _rp(request)
    opts = wa.generate_registration_options(
        rp_id=rp_id, rp_name="smart-scan", user_name=u.username, user_id=str(u.id).encode(),
        user_display_name=u.display_name or u.username,
        authenticator_selection=st.AuthenticatorSelectionCriteria(
            resident_key=st.ResidentKeyRequirement.REQUIRED, user_verification=st.UserVerificationRequirement.PREFERRED),
        exclude_credentials=[st.PublicKeyCredentialDescriptor(id=b2b(p.credential_id))
                             for p in s.scalars(select(Passkey).where(Passkey.user_id == u.id))])
    response.set_cookie("smartscan_wa", sign({"c": b2s(opts.challenge), "uid": u.id}, "webauthn-reg"),
                        httponly=True, samesite="strict", max_age=300)
    return json.loads(wa.options_to_json(opts))


class PasskeyFinishIn(BaseModel):
    credential: dict
    name: str = ""


@account.post("/passkeys/finish")
def passkey_register_finish(body: PasskeyFinishIn, request: Request, response: Response,
                            viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    wa, b2b, b2s, _ = _wa()
    data = unsign(request.cookies.get("smartscan_wa", ""), "webauthn-reg", 300)
    if not data or data.get("uid") != viewer.id:
        raise HTTPException(400, "Registrierung abgelaufen – bitte erneut versuchen")
    rp_id, origin = _rp(request)
    try:
        v = wa.verify_registration_response(credential=body.credential, expected_challenge=b2b(data["c"]),
                                            expected_rp_id=rp_id, expected_origin=origin)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"Passkey konnte nicht geprüft werden: {exc}")
    pk = Passkey(user_id=viewer.id, credential_id=b2s(v.credential_id), public_key=b2s(v.credential_public_key),
                 sign_count=v.sign_count, name=(body.name or "Passkey").strip()[:120],
                 transports=(body.credential.get("response") or {}).get("transports") or [])
    s.add(pk)
    s.commit()
    response.delete_cookie("smartscan_wa")
    return {"ok": True, "id": pk.id}


@public.post("/login/passkey/begin")
def passkey_login_begin(request: Request, response: Response, s: Session = Depends(db.get_session)):
    if not auth_settings(s)["passkeys"]:
        raise HTTPException(403, "Passkeys sind deaktiviert")
    wa, _, b2s, st = _wa()
    rp_id, _ = _rp(request)
    opts = wa.generate_authentication_options(rp_id=rp_id, user_verification=st.UserVerificationRequirement.PREFERRED)
    response.set_cookie("smartscan_wa", sign({"c": b2s(opts.challenge)}, "webauthn-auth"), httponly=True,
                        samesite="strict", max_age=300)
    return json.loads(wa.options_to_json(opts))


class PasskeyLoginIn(BaseModel):
    credential: dict


@public.post("/login/passkey/finish")
def passkey_login_finish(body: PasskeyLoginIn, request: Request, response: Response,
                         s: Session = Depends(db.get_session)):
    wa, b2b, _, _ = _wa()
    data = unsign(request.cookies.get("smartscan_wa", ""), "webauthn-auth", 300)
    if not data:
        raise HTTPException(400, "Anmeldung abgelaufen – bitte erneut versuchen")
    pk = s.scalar(select(Passkey).where(Passkey.credential_id == body.credential.get("id", "")))
    if not pk:
        time.sleep(0.6)
        raise HTTPException(401, "Dieser Passkey ist nicht (mehr) registriert")
    rp_id, origin = _rp(request)
    try:
        v = wa.verify_authentication_response(credential=body.credential, expected_challenge=b2b(data["c"]),
                                              expected_rp_id=rp_id, expected_origin=origin,
                                              credential_public_key=b2b(pk.public_key),
                                              credential_current_sign_count=pk.sign_count)
    except Exception as exc:  # noqa: BLE001
        time.sleep(0.6)
        raise HTTPException(401, f"Passkey abgelehnt: {exc}")
    u = s.get(User, pk.user_id)
    if not u or u.disabled:
        raise HTTPException(403, "Konto deaktiviert")
    pk.sign_count, pk.last_used = v.new_sign_count, utcnow()
    response.delete_cookie("smartscan_wa")
    set_session(response, u, "passkey", s)
    return {"ok": True}


# =================================================================== OIDC
_disco: dict = {}


def _discovery(o: dict) -> dict:
    iss = o["issuer"].rstrip("/")
    hit = _disco.get(iss)
    if hit and hit[0] > time.time():
        return hit[1]
    r = requests.get(iss + "/.well-known/openid-configuration", timeout=10, verify=bool(o.get("verify_tls", True)))
    r.raise_for_status()
    d = r.json()
    _disco[iss] = (time.time() + 3600, d)
    return d


def _redirect_uri(request: Request) -> str:
    base = (config.PUBLIC_URL or str(request.base_url)).rstrip("/")
    return base + "/api/auth/oidc/callback"


def _jwt_claims(token: str) -> dict:
    """Payload eines JWT lesen. Die Tokens kommen direkt vom Token-Endpunkt des IdP (TLS, Client-Secret) –
    nach OIDC Core 3.1.3.7 genügt dann die Prüfung von Aussteller, Empfänger, Ablauf und Nonce."""
    try:
        part = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (IndexError, ValueError):
        return {}


def _claim(claims: dict, path: str):
    cur = claims
    for key in [p for p in (path or "").split(".") if p]:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(key)
    return cur


@public.get("/auth/oidc/login")
def oidc_login(request: Request, s: Session = Depends(db.get_session)):
    o = auth_settings(s)["oidc"]
    if not (o["enabled"] and o["issuer"] and o["client_id"]):
        raise HTTPException(404, "OIDC ist nicht eingerichtet")
    d = _discovery(o)
    state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    q = {"response_type": "code", "client_id": o["client_id"], "redirect_uri": _redirect_uri(request),
         "scope": o["scopes"] or "openid", "state": state, "nonce": nonce,
         "code_challenge": challenge, "code_challenge_method": "S256"}
    resp = RedirectResponse(d["authorization_endpoint"] + "?" + urlencode(q), status_code=302)
    resp.set_cookie("smartscan_oidc", sign({"s": state, "n": nonce, "v": verifier}, "oidc"), httponly=True,
                    samesite="lax", max_age=600)
    return resp


def _oidc_error(msg: str):
    return RedirectResponse("/?login_error=" + requests.utils.quote(msg), status_code=302)


@public.get("/auth/oidc/callback")
def oidc_callback(request: Request, code: str = "", state: str = "", error: str = "", error_description: str = "",
                  s: Session = Depends(db.get_session)):
    if error:
        return _oidc_error(f"Anmeldung abgebrochen: {error_description or error}")
    o = auth_settings(s)["oidc"]
    data = unsign(request.cookies.get("smartscan_oidc", ""), "oidc", 600)
    if not data or data.get("s") != state or not code:
        return _oidc_error("Anmeldung abgelaufen – bitte erneut versuchen")
    try:
        d = _discovery(o)
        r = requests.post(d["token_endpoint"], data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": _redirect_uri(request),
            "client_id": o["client_id"], "client_secret": decrypt(o.get("client_secret") or ""),
            "code_verifier": data["v"]}, timeout=15, verify=bool(o.get("verify_tls", True)))
        if r.status_code != 200:
            return _oidc_error(f"Token-Abruf fehlgeschlagen (HTTP {r.status_code}): {r.text[:200]}")
        tok = r.json()
    except requests.RequestException as exc:
        return _oidc_error(f"Identity Provider nicht erreichbar: {exc}")
    idc = _jwt_claims(tok.get("id_token", ""))
    aud = idc.get("aud")
    if (idc.get("iss", "").rstrip("/") != o["issuer"].rstrip("/") or
            (o["client_id"] not in aud if isinstance(aud, list) else aud != o["client_id"]) or
            idc.get("exp", 0) < time.time() - 60 or idc.get("nonce") != data.get("n")):
        return _oidc_error("ID-Token ungültig (Aussteller, Empfänger, Ablauf oder Nonce passen nicht)")
    # Rollen stehen bei Keycloak standardmäßig nur im Access-Token – beide und userinfo zusammenführen
    claims = {**_jwt_claims(tok.get("access_token", "")), **idc}
    if d.get("userinfo_endpoint") and tok.get("access_token"):
        try:
            ui = requests.get(d["userinfo_endpoint"], headers={"Authorization": f"Bearer {tok['access_token']}"},
                              timeout=10, verify=bool(o.get("verify_tls", True)))
            if ui.status_code == 200:
                claims = {**claims, **ui.json()}
        except requests.RequestException:
            pass
    sub = str(idc.get("sub") or "")
    username = str(_claim(claims, o["username_claim"]) or claims.get("preferred_username") or claims.get("email") or sub)[:120]
    u = s.scalar(select(User).where(User.oidc_sub == sub, User.oidc_issuer == o["issuer"]))
    if not u:
        if not o.get("auto_create", True):
            return _oidc_error(f"Für „{username}“ gibt es kein Konto in smart-scan – bitte einen Admin fragen")
        name, n = username, 2
        while s.scalar(select(User).where(User.username == name)):
            name, n = f"{username}-{n}", n + 1
        u = User(username=name, oidc_sub=sub, oidc_issuer=o["issuer"], role="user")
        s.add(u)
    if u.disabled:
        return _oidc_error("Konto deaktiviert")
    u.display_name = str(claims.get("name") or u.display_name or "")[:120]
    u.email = str(claims.get("email") or u.email or "")[:200]
    if o.get("admin_claim") and o.get("admin_value"):
        val = _claim(claims, o["admin_claim"])
        vals = val if isinstance(val, list) else [val] if val is not None else []
        # Gruppen kommen bei Keycloak oft als Pfad („/smartscan-admin“)
        want = o["admin_value"].strip("/")
        u.role = "admin" if any(str(v).strip("/") == want for v in vals) else "user"
    s.commit()
    resp = RedirectResponse("/", status_code=302)
    resp.delete_cookie("smartscan_oidc")
    set_session(resp, u, "oidc", s)
    return resp


# ========================================================== eigenes Konto
@account.get("")
def get_account(request: Request, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    u = s.get(User, viewer.id) if viewer.id else None
    if not u:
        raise HTTPException(400, "Ohne Anmeldung (AUTH_DISABLED) gibt es kein Konto")
    rp_id, origin = _rp(request)
    return {"username": u.username, "display_name": u.display_name, "email": u.email, "role": u.role,
            "has_password": bool(u.password_hash), "oidc": bool(u.oidc_sub), "totp_enabled": u.totp_enabled,
            "recovery_left": len(u.recovery_codes or []),
            "passkeys": [{"id": p.id, "name": p.name, "created_at": p.created_at.isoformat(),
                          "last_used": p.last_used.isoformat() if p.last_used else None}
                         for p in s.scalars(select(Passkey).where(Passkey.user_id == u.id))],
            "webauthn_secure": origin.startswith("https://") or rp_id in ("localhost", "127.0.0.1"),
            "last_login": u.last_login.isoformat() if u.last_login else None, "last_login_method": u.last_login_method}


class AccountIn(BaseModel):
    display_name: str = ""
    email: str = ""


@account.put("")
def put_account(body: AccountIn, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    u = s.get(User, viewer.id) or _no_user()
    u.display_name, u.email = body.display_name.strip()[:120], body.email.strip()[:200]
    s.commit()
    return {"ok": True}


def _no_user():
    raise HTTPException(400, "Kein Konto")


class PasswordIn(BaseModel):
    current: str = ""
    new: str


@account.post("/password")
def change_password(body: PasswordIn, response: Response, viewer: Viewer = Depends(current_user),
                    s: Session = Depends(db.get_session)):
    u = s.get(User, viewer.id) or _no_user()
    if u.password_hash and not verify_password(body.current, u.password_hash):
        _fail()
    if (p := password_problem(body.new)):
        raise HTTPException(400, p)
    u.password_hash = hash_password(body.new)
    u.session_version += 1   # andere Sitzungen beenden
    set_session(response, u, u.last_login_method or "password", s)
    return {"ok": True}


@account.post("/totp/setup")
def totp_setup(viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    u = s.get(User, viewer.id) or _no_user()
    secret = new_totp_secret()
    uri = totp_uri(secret, u.username)
    return {"secret": secret, "uri": uri, "qr": qr_svg(uri), "ticket": sign({"uid": u.id, "secret": secret}, "totp-setup")}


class TotpEnableIn(BaseModel):
    ticket: str
    code: str


@account.post("/totp/enable")
def totp_enable(body: TotpEnableIn, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    data = unsign(body.ticket, "totp-setup", 900)
    if not data or data.get("uid") != viewer.id:
        raise HTTPException(400, "Einrichtung abgelaufen – bitte neu beginnen")
    if not verify_totp(data["secret"], body.code):
        raise HTTPException(400, "Code stimmt nicht – Uhrzeit des Handys prüfen und neuen Code eingeben")
    u = s.get(User, viewer.id)
    set_totp_secret(u, data["secret"])
    u.totp_enabled = True
    plain, hashed = new_recovery_codes()
    u.recovery_codes = hashed
    s.commit()
    return {"ok": True, "recovery_codes": plain}


class TotpDisableIn(BaseModel):
    code: str


@account.post("/totp/disable")
def totp_disable(body: TotpDisableIn, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    u = s.get(User, viewer.id) or _no_user()
    if not (verify_totp(totp_secret(u), body.code) or use_recovery_code(u, body.code)):
        raise HTTPException(400, "Code ungültig")
    u.totp_enabled, u.totp_secret, u.recovery_codes = False, "", []
    s.commit()
    return {"ok": True}


@account.post("/totp/recovery")
def totp_new_recovery(body: TotpDisableIn, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    u = s.get(User, viewer.id) or _no_user()
    if not u.totp_enabled or not verify_totp(totp_secret(u), body.code):
        raise HTTPException(400, "Code ungültig")
    plain, hashed = new_recovery_codes()
    u.recovery_codes = hashed
    s.commit()
    return {"recovery_codes": plain}


# ------------------------------------------------------------ API-Schlüssel
MAX_API_KEYS = 20


def _key_dict(k: ApiKey) -> dict:
    return {"id": k.id, "name": k.name, "prefix": k.prefix, "created_at": k.created_at.isoformat(),
            "last_used": k.last_used.isoformat() if k.last_used else None, "last_ip": k.last_ip}


@account.get("/api-keys")
def list_api_keys(viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    return [_key_dict(k) for k in s.scalars(select(ApiKey).where(ApiKey.user_id == viewer.id).order_by(ApiKey.created_at))]


class ApiKeyIn(BaseModel):
    name: str = ""


@account.post("/api-keys")
def create_api_key(body: ApiKeyIn, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    """Neuen Schlüssel erzeugen – der Klartext steht nur in dieser Antwort."""
    u = s.get(User, viewer.id) if viewer.id else None
    if not u:
        raise HTTPException(400, "Ohne Anmeldung (AUTH_DISABLED) gibt es keine API-Schlüssel")
    if s.scalar(select(func.count()).select_from(ApiKey).where(ApiKey.user_id == u.id)) >= MAX_API_KEYS:
        raise HTTPException(409, f"Höchstens {MAX_API_KEYS} API-Schlüssel je Benutzer")
    plain = API_KEY_PREFIX + secrets.token_urlsafe(30)
    k = ApiKey(user_id=u.id, name=body.name.strip()[:120] or "API-Schlüssel", prefix=plain[:8],
               key_hash=hash_api_key(plain))
    s.add(k)
    s.commit()
    return {**_key_dict(k), "key": plain}


@account.patch("/api-keys/{kid}")
def rename_api_key(kid: int, body: ApiKeyIn, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    k = s.get(ApiKey, kid)
    if not k or k.user_id != viewer.id:
        raise HTTPException(404)
    k.name = body.name.strip()[:120] or "API-Schlüssel"
    s.commit()
    return {"ok": True}


@account.delete("/api-keys/{kid}")
def delete_api_key(kid: int, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    k = s.get(ApiKey, kid)
    if not k or k.user_id != viewer.id:
        raise HTTPException(404)
    s.delete(k)
    s.commit()
    return {"ok": True}


class PasskeyPatch(BaseModel):
    name: str


@account.patch("/passkeys/{pid}")
def rename_passkey(pid: int, body: PasskeyPatch, viewer: Viewer = Depends(current_user),
                   s: Session = Depends(db.get_session)):
    pk = s.get(Passkey, pid)
    if not pk or pk.user_id != viewer.id:
        raise HTTPException(404)
    pk.name = body.name.strip()[:120] or "Passkey"
    s.commit()
    return {"ok": True}


@account.delete("/passkeys/{pid}")
def delete_passkey(pid: int, viewer: Viewer = Depends(current_user), s: Session = Depends(db.get_session)):
    pk = s.get(Passkey, pid)
    if not pk or pk.user_id != viewer.id:
        raise HTTPException(404)
    s.delete(pk)
    s.commit()
    return {"ok": True}


# ===================================================== Benutzerverwaltung
def _user_dict(u: User, s) -> dict:
    return {"id": u.id, "username": u.username, "display_name": u.display_name, "email": u.email, "role": u.role,
            "disabled": u.disabled, "has_password": bool(u.password_hash), "oidc": bool(u.oidc_sub),
            "totp_enabled": u.totp_enabled,
            "passkeys": len(list(s.scalars(select(Passkey.id).where(Passkey.user_id == u.id)))),
            "api_keys": len(list(s.scalars(select(ApiKey.id).where(ApiKey.user_id == u.id)))),
            "scanner_ids": u.scanner_ids,
            "targets": len(list(s.scalars(select(Target.id).where(Target.owner_id == u.id)))),
            "integrations": len(list(s.scalars(select(Integration.id).where(Integration.user_id == u.id)))),
            "created_at": u.created_at.isoformat(), "last_login": u.last_login.isoformat() if u.last_login else None,
            "last_login_method": u.last_login_method}


@admin.get("/users")
def list_users(s: Session = Depends(db.get_session)):
    return [_user_dict(u, s) for u in s.scalars(select(User).order_by(User.username))]


class UserIn(BaseModel):
    username: str
    display_name: str = ""
    email: str = ""
    role: str = "user"
    password: str = ""
    disabled: bool = False
    scanner_access: str | None = None    # "all" | "selected" – fehlt: unverändert lassen
    scanner_ids: list[int] = []


def _apply_scanner_access(u: User, body: UserIn):
    if body.scanner_access == "all":
        u.scanner_ids = None
    elif body.scanner_access == "selected":
        u.scanner_ids = sorted({int(i) for i in body.scanner_ids})
    elif body.scanner_access is not None:
        raise HTTPException(400, "Unbekannter Scanner-Zugriff")


@admin.post("/users")
def create_user(body: UserIn, s: Session = Depends(db.get_session)):
    name = body.username.strip()
    if not name:
        raise HTTPException(400, "Benutzername fehlt")
    if s.scalar(select(User).where(User.username == name)):
        raise HTTPException(409, "Benutzername ist schon vergeben")
    if body.role not in ROLES:
        raise HTTPException(400, "Unbekannte Rolle")
    if body.password and (p := password_problem(body.password)):
        raise HTTPException(400, p)
    u = User(username=name[:120], display_name=body.display_name.strip()[:120], email=body.email.strip()[:200],
             role=body.role, password_hash=hash_password(body.password) if body.password else "", disabled=body.disabled)
    _apply_scanner_access(u, body)
    s.add(u)
    s.commit()
    return _user_dict(u, s)


@admin.put("/users/{uid}")
def update_user(uid: int, body: UserIn, viewer: Viewer = Depends(require_admin), s: Session = Depends(db.get_session)):
    u = s.get(User, uid) or _404()
    if body.role not in ROLES:
        raise HTTPException(400, "Unbekannte Rolle")
    demote = u.role == "admin" and (body.role != "admin" or body.disabled)
    if demote and admin_count(s) <= 1:
        raise HTTPException(409, "Mindestens ein aktiver Admin muss bleiben")
    name = body.username.strip()
    if name != u.username and s.scalar(select(User).where(User.username == name)):
        raise HTTPException(409, "Benutzername ist schon vergeben")
    u.username, u.display_name, u.email = name[:120], body.display_name.strip()[:120], body.email.strip()[:200]
    if body.disabled and not u.disabled:
        u.session_version += 1
    u.role, u.disabled = body.role, body.disabled
    _apply_scanner_access(u, body)
    if body.password:
        if (p := password_problem(body.password)):
            raise HTTPException(400, p)
        u.password_hash = hash_password(body.password)
        u.session_version += 1
    s.commit()
    return _user_dict(u, s)


@admin.post("/users/{uid}/reset-2fa")
def reset_2fa(uid: int, s: Session = Depends(db.get_session)):
    u = s.get(User, uid) or _404()
    u.totp_enabled, u.totp_secret, u.recovery_codes = False, "", []
    for pk in s.scalars(select(Passkey).where(Passkey.user_id == uid)):
        s.delete(pk)
    u.session_version += 1
    s.commit()
    return {"ok": True}


@admin.delete("/users/{uid}")
def delete_user(uid: int, viewer: Viewer = Depends(require_admin), s: Session = Depends(db.get_session)):
    u = s.get(User, uid) or _404()
    if u.id == viewer.id:
        raise HTTPException(409, "Das eigene Konto kann nicht gelöscht werden")
    if u.role == "admin" and admin_count(s) <= 1:
        raise HTTPException(409, "Mindestens ein aktiver Admin muss bleiben")
    # Integrationen und Integrationsprofile des Benutzers entfernen, Dashboard löschen
    for p in s.scalars(select(Profile).where(Profile.owner_id == uid)):
        s.delete(p)
    for i in s.scalars(select(Integration).where(Integration.user_id == uid)):
        s.delete(i)
    for k in s.scalars(select(ApiKey).where(ApiKey.user_id == uid)):
        s.delete(k)
    for t in s.scalars(select(Target).where(Target.owner_id == uid)):   # eigene Speicherziele
        s.delete(t)
    kv = s.get(KV, f"dashboard:u{uid}")
    if kv:
        s.delete(kv)
    s.delete(u)
    s.commit()
    return {"ok": True}


def _404():
    raise HTTPException(404, "Nicht gefunden")


# ------------------------------------------------------ Anmelde-Einstellungen
@admin.get("/auth-settings")
def get_auth_settings(request: Request, s: Session = Depends(db.get_session)):
    st = auth_settings(s)
    st["oidc"]["client_secret"] = MASK if st["oidc"].get("client_secret") else ""
    rp_id, origin = _rp(request)
    return {**st, "redirect_uri": _redirect_uri(request), "rp_id": rp_id, "origin": origin,
            "public_url": config.PUBLIC_URL}


class AuthSettingsIn(BaseModel):
    local_login: bool = True
    passkeys: bool = True
    require_2fa: bool = False
    oidc: dict = {}


@admin.put("/auth-settings")
def put_auth_settings(body: AuthSettingsIn, s: Session = Depends(db.get_session)):
    old = auth_settings(s)
    o = {**AUTH_DEFAULTS["oidc"], **{k: v for k, v in body.oidc.items() if k in AUTH_DEFAULTS["oidc"]}}
    sec = o.get("client_secret") or ""
    o["client_secret"] = old["oidc"].get("client_secret", "") if sec == MASK else (encrypt(sec) if sec else "")
    o["issuer"] = str(o.get("issuer") or "").strip().rstrip("/")
    if o["enabled"] and not (o["issuer"] and o["client_id"]):
        raise HTTPException(400, "Für OIDC werden Issuer-URL und Client-ID benötigt")
    if not body.local_login and not o["enabled"] and not body.passkeys:
        raise HTTPException(400, "Mindestens eine Anmeldeart muss aktiv bleiben")
    s.merge(KV(key="auth_settings", value=json.dumps({"local_login": body.local_login, "passkeys": body.passkeys,
                                                     "require_2fa": body.require_2fa, "oidc": o})))
    s.commit()
    _disco.clear()
    return {"ok": True}


class OidcTestIn(BaseModel):
    issuer: str
    verify_tls: bool = True


@admin.post("/auth-settings/oidc-test")
def oidc_test(body: OidcTestIn):
    try:
        r = requests.get(body.issuer.rstrip("/") + "/.well-known/openid-configuration", timeout=10,
                         verify=body.verify_tls)
        r.raise_for_status()
        d = r.json()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"Discovery fehlgeschlagen: {exc}")
    return {"issuer": d.get("issuer"), "authorization_endpoint": d.get("authorization_endpoint"),
            "token_endpoint": d.get("token_endpoint"), "userinfo_endpoint": d.get("userinfo_endpoint"),
            "scopes_supported": d.get("scopes_supported", [])[:30]}

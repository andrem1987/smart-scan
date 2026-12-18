"""Benutzer: Passwörter, TOTP (2FA), Wiederherstellungscodes, Sitzungen, Rechte."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import struct
import time
from dataclasses import dataclass
from urllib.parse import quote

from fastapi import Depends, HTTPException, Request
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import func, select

from . import config, db
from .db import ApiKey, User, utcnow
from .security import decrypt, encrypt

COOKIE = "smartscan_session"
SESSION_DAYS = 14
ROLES = ("user", "admin")


# --------------------------------------------------------------- Passwörter
def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    n, r, p = 2 ** 14, 8, 1
    dk = hashlib.scrypt(pw.encode(), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, dk = stored.split("$")
        if algo != "scrypt":
            return False
        calc = hashlib.scrypt(pw.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                              dklen=len(base64.b64decode(dk)))
        return hmac.compare_digest(calc, base64.b64decode(dk))
    except (ValueError, TypeError):
        return False


def password_problem(pw: str) -> str:
    if len(pw or "") < 8:
        return "Das Passwort muss mindestens 8 Zeichen lang sein"
    return ""


# ------------------------------------------------------------- TOTP (2FA)
def new_totp_secret() -> str:
    return base64.b32encode(os.urandom(20)).decode().rstrip("=")


def _totp(secret: str, counter: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8), casefold=True)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    off = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[off:off + 4])[0] & 0x7FFFFFFF) % 1_000_000
    return f"{code:06d}"


def totp_now(secret: str, at: float | None = None) -> str:
    return _totp(secret, int((at or time.time()) // 30))


def verify_totp(secret: str, code: str, window: int = 1) -> bool:
    code = "".join(ch for ch in (code or "") if ch.isdigit())
    if len(code) != 6 or not secret:
        return False
    now = int(time.time() // 30)
    return any(hmac.compare_digest(_totp(secret, now + d), code) for d in range(-window, window + 1))


def totp_uri(secret: str, username: str) -> str:
    return (f"otpauth://totp/{quote('smart-scan')}:{quote(username)}?secret={secret}"
            f"&issuer={quote('smart-scan')}&algorithm=SHA1&digits=6&period=30")


def qr_svg(data: str) -> str:
    import segno
    import io
    buf = io.BytesIO()
    segno.make(data, error="m").save(buf, kind="svg", scale=5, border=2, dark="#111", light="#fff", xmldecl=False,
                                    svgns=True)
    return buf.getvalue().decode()


def new_recovery_codes(n: int = 8) -> tuple[list[str], list[str]]:
    plain = [f"{secrets.token_hex(2)}-{secrets.token_hex(2)}-{secrets.token_hex(2)}" for _ in range(n)]
    return plain, [hashlib.sha256(c.encode()).hexdigest() for c in plain]


def use_recovery_code(user: User, code: str) -> bool:
    h = hashlib.sha256((code or "").strip().lower().encode()).hexdigest()
    codes = list(user.recovery_codes or [])
    if h in codes:
        codes.remove(h)
        user.recovery_codes = codes
        return True
    return False


def totp_secret(user: User) -> str:
    return decrypt(user.totp_secret) if user.totp_secret else ""


def set_totp_secret(user: User, secret: str):
    user.totp_secret = encrypt(secret) if secret else ""


# -------------------------------------------------------------- Sitzungen
def _ser(salt: str = "session"):
    return URLSafeTimedSerializer(config.SECRET_KEY, salt=salt)


def session_cookie(user: User) -> str:
    return _ser().dumps({"uid": user.id, "v": user.session_version})


def set_session(response, user: User, method: str, s):
    user.last_login = utcnow()
    user.last_login_method = method
    s.commit()
    response.set_cookie(COOKIE, session_cookie(user), httponly=True, samesite="lax", max_age=SESSION_DAYS * 86400,
                        secure=False)


def sign(data: dict, salt: str) -> str:
    return _ser(salt).dumps(data)


def unsign(token: str, salt: str, max_age: int) -> dict | None:
    try:
        return _ser(salt).loads(token, max_age=max_age)
    except BadSignature:
        return None


@dataclass
class Viewer:
    """Angemeldeter Benutzer für eine Anfrage."""
    id: int | None
    username: str
    role: str
    scanners: frozenset | None = None     # erlaubte Scanner-IDs; None = alle (Admins immer alle)

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def restricted(self) -> bool:
        return not self.is_admin and self.scanners is not None

    def can_use_scanner(self, scanner_id) -> bool:
        return not self.restricted or scanner_id in self.scanners

    def can_see_job(self, job_user_id, scanner_id=None) -> bool:
        """Admins sehen alles; eigene Jobs immer; Tasten-Scans (ohne Benutzer) nur an erlaubten Scannern."""
        if self.is_admin or (job_user_id is not None and job_user_id == self.id):
            return True
        return job_user_id is None and (scanner_id is None or self.can_use_scanner(scanner_id))


def viewer_for(u: User) -> Viewer:
    ids = u.scanner_ids
    return Viewer(u.id, u.username, u.role, None if ids is None else frozenset(int(i) for i in ids))


ANON = Viewer(None, "anonymous", "admin")


def current_user(request: Request) -> Viewer:
    if config.AUTH_DISABLED:
        return ANON
    raw = request.cookies.get(COOKIE)
    data = unsign(raw, "session", SESSION_DAYS * 86400) if raw else None
    if data and "uid" in data:
        with db.SessionLocal() as s:
            u = s.get(User, data["uid"])
            if u and not u.disabled and u.session_version == data.get("v"):
                return viewer_for(u)
    raise HTTPException(401, "Nicht angemeldet")


# ------------------------------------------------------------ API-Schlüssel
API_KEY_PREFIX = "ssk_"


def hash_api_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _api_key_from(request: Request) -> str:
    auth = request.headers.get("authorization") or ""
    if auth[:7].lower() == "bearer ":
        return auth[7:].strip()
    return (request.headers.get("x-api-key") or "").strip()


def api_viewer(request: Request) -> Viewer:
    """Für /api/v1: API-Schlüssel (Authorization: Bearer ssk_… oder X-API-Key) oder die normale
    Browser-Sitzung. Ein Schlüssel handelt mit den Rechten seines Benutzers, aber nur lesend –
    er gilt ausschließlich für /api/v1."""
    key = _api_key_from(request)
    if not key:
        return current_user(request)
    if not key.startswith(API_KEY_PREFIX):
        raise HTTPException(401, "Ungültiger API-Schlüssel")
    with db.SessionLocal() as s:
        k = s.scalar(select(ApiKey).where(ApiKey.key_hash == hash_api_key(key)))
        u = s.get(User, k.user_id) if k else None
        if not k or not u or u.disabled:
            raise HTTPException(401, "Ungültiger API-Schlüssel")
        now = utcnow()
        if not k.last_used or (now - k.last_used).total_seconds() > 60:   # nicht bei jedem Abruf schreiben
            k.last_used, k.last_ip = now, (request.client.host if request.client else "")[:64]
            s.commit()
        return viewer_for(u)


def require_admin(viewer: Viewer = Depends(current_user)) -> Viewer:
    if not viewer.is_admin:
        raise HTTPException(403, "Nur für Administratoren")
    return viewer


# --------------------------------------------------------------- Bootstrap
def bootstrap(s):
    """Erster Start: Admin aus ADMIN_USER/ADMIN_PASSWORD anlegen (danach in der App verwaltet)."""
    if s.scalar(select(func.count()).select_from(User)):
        return
    u = User(username=config.ADMIN_USER or "admin", display_name="Administrator", role="admin",
             password_hash=hash_password(config.ADMIN_PASSWORD) if config.ADMIN_PASSWORD else "")
    s.add(u)
    s.commit()
    print(f"[smart-scan] Admin-Benutzer „{u.username}“ angelegt (Passwort aus ADMIN_PASSWORD)", flush=True)


def admin_count(s) -> int:
    return s.scalar(select(func.count()).select_from(User).where(User.role == "admin", User.disabled.is_(False))) or 0

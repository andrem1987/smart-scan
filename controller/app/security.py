from __future__ import annotations

import base64
import hashlib
import hmac

from cryptography.fernet import Fernet, InvalidToken
from fastapi import Header, HTTPException, Request
from itsdangerous import BadSignature, URLSafeTimedSerializer

from smartscan_common import targets as tmod

from . import config

COOKIE = "smartscan_session"
MASK = "••••••••"


def _fernet() -> Fernet:
    key = base64.urlsafe_b64encode(hashlib.sha256(("enc:" + config.SECRET_KEY).encode()).digest())
    return Fernet(key)


def encrypt(value: str) -> str:
    return "enc:" + _fernet().encrypt(value.encode()).decode()


def decrypt(value):
    if isinstance(value, str) and value.startswith("enc:"):
        try:
            return _fernet().decrypt(value[4:].encode()).decode()
        except InvalidToken:
            return ""
    return value


def store_target_config(ttype: str, new: dict, old: dict | None = None) -> dict:
    """Secrets verschlüsseln; maskierte Werte aus der UI behalten den alten Wert."""
    old = old or {}
    out = {}
    secrets = tmod.secret_fields(ttype)
    for k, v in new.items():
        if k in secrets:
            if v == MASK:
                out[k] = old.get(k, "")
            elif v:
                out[k] = encrypt(str(v))
            else:
                out[k] = ""
        else:
            out[k] = v
    return out


def reveal_target_config(ttype: str, cfg: dict) -> dict:
    return {k: decrypt(v) for k, v in cfg.items()}


def mask_target_config(ttype: str, cfg: dict) -> dict:
    secrets = tmod.secret_fields(ttype)
    return {k: (MASK if (k in secrets and v) else v) for k, v in cfg.items()}


# ---------------------------------------------------------------- Sessions
def _serializer():
    return URLSafeTimedSerializer(config.SECRET_KEY, salt="session")


def make_session_cookie(user: str) -> str:
    return _serializer().dumps({"u": user})


def check_login(user: str, password: str) -> bool:
    return hmac.compare_digest(user, config.ADMIN_USER) and hmac.compare_digest(password, config.ADMIN_PASSWORD)


def require_user(request: Request) -> str:
    if config.AUTH_DISABLED:
        return "anonymous"
    raw = request.cookies.get(COOKIE)
    if raw:
        try:
            return _serializer().loads(raw, max_age=14 * 86400)["u"]
        except BadSignature:
            pass
    raise HTTPException(401, "Nicht angemeldet")


def require_node(authorization: str = Header(""), x_node_id: str = Header("")) -> str:
    token = authorization.removeprefix("Bearer ").strip()
    if not token or not hmac.compare_digest(token, config.NODE_TOKEN):
        raise HTTPException(401, "Ungültiges Node-Token")
    if not x_node_id:
        raise HTTPException(400, "X-Node-Id fehlt")
    return x_node_id

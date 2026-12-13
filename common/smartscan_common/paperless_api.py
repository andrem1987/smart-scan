"""Paperless-ngx-REST-Client für Speicherziel und Integration: Aushandeln der API-Version
(Paperless antwortet sonst ggf. mit HTTP 406) und verständliche Fehlermeldungen."""
from __future__ import annotations

import re

import requests


class PaperlessError(Exception):
    pass


_MAX_API_VERSION = 12            # höchste API-Version, die beim Aushandeln probiert wird
_API_VERSION: dict[str, int] = {}  # Basis-URL → ausgehandelte Version (nur nach HTTP 406)
PROBE = "/api/ui_settings/"      # braucht nur ein gültiges Token, keine weiteren Rechte
LABEL = {"/api/correspondents/": "Korrespondenten", "/api/document_types/": "Dokumenttypen", "/api/tags/": "Tags"}

_STATUS_HINT = {
    400: "Paperless hat die Anfrage als ungültig abgelehnt.",
    401: "Das API-Token wird nicht akzeptiert – Token in Paperless (Mein Profil → API-Token) prüfen bzw. neu erzeugen "
         "und vollständig einfügen.",
    403: "Das Token ist gültig, aber dem Paperless-Benutzer fehlt die Berechtigung dafür (Paperless → Benutzer & "
         "Gruppen → Berechtigungen).",
    404: "Unter dieser Adresse gibt es keine Paperless-API. Basis-URL prüfen – ohne „/api“ und mit eventuellem "
         "Unterpfad (z. B. https://server.de/paperless).",
    405: "Methode nicht erlaubt – die URL zeigt vermutlich nicht direkt auf Paperless (Weiterleitung oder falscher "
         "Unterpfad).",
    406: "Paperless lehnt den Accept-Header bzw. die API-Version ab, und keine der Versionen 1–%d wurde akzeptiert. "
         "Steht ein Reverse-Proxy davor, der Header verändert?" % _MAX_API_VERSION,
    408: "Zeitüberschreitung auf dem Server.",
    413: "Die Datei ist zu groß für Paperless bzw. den Reverse-Proxy davor (z. B. client_max_body_size bei nginx).",
    415: "Dateityp wird von Paperless nicht unterstützt.",
    429: "Zu viele Anfragen – Paperless bzw. der Proxy begrenzt die Rate. Später erneut versuchen.",
    500: "Interner Fehler in Paperless – Details stehen im Paperless-Log (docker logs paperless).",
    502: "Der Reverse-Proxy erreicht Paperless nicht (Bad Gateway) – läuft der Paperless-Container?",
    503: "Paperless ist gerade nicht verfügbar (startet noch oder Wartung).",
    504: "Der Reverse-Proxy hat zu lange auf Paperless gewartet (Gateway Timeout).",
}


def _short(exc, n=200):
    t = str(exc)
    return t if len(t) <= n else t[:n] + " …"


def _detail(r) -> str:
    """Fehlertext aus der Antwort: DRF-JSON ({"detail": …} oder Feldfehler), sonst Klartext; HTML wird erkannt."""
    try:
        d = r.json()
    except ValueError:
        body = (r.text or "").strip()
        if not body:
            return ""
        if body[:200].lower().lstrip().startswith(("<!doctype", "<html")) or "<html" in body[:500].lower():
            m = re.search(r"<title>(.*?)</title>", body, re.I | re.S)
            return "Antwort ist eine HTML-Seite" + (f" („{m.group(1).strip()[:80]}“)" if m else "") + \
                " statt JSON – vermutlich eine Anmeldeseite oder Fehlerseite eines Reverse-Proxys"
        return body[:200]
    if isinstance(d, dict):
        if "detail" in d and len(d) == 1:
            return str(d["detail"])
        parts = []
        for k, v in d.items():
            v = ", ".join(map(str, v)) if isinstance(v, list) else str(v)
            parts.append(v if k in ("detail", "non_field_errors") else f"{k}: {v}")
        return "; ".join(parts)[:300]
    if isinstance(d, list):
        return "; ".join(map(str, d))[:300]
    return str(d)[:300]


def _explain(r, what) -> str:
    reason = r.reason or ""
    msg = f"{what}: HTTP {r.status_code}" + (f" {reason}" if reason else "")
    hint = _STATUS_HINT.get(r.status_code) or ("Fehler auf dem Server." if r.status_code >= 500 else "")
    det = _detail(r)
    out = msg + (f" – {hint}" if hint else "")
    if det:
        out += f"\nAntwort von Paperless: {det}"
    return out


def json_of(r, what):
    try:
        return r.json()
    except ValueError:
        raise PaperlessError(f"{what}: Paperless hat kein JSON geliefert. {_detail(r) or 'Leere Antwort.'} – "
                               "URL prüfen (zeigt sie wirklich auf Paperless?).")


def url(cfg, path):
    base = (cfg.get("url") or "").strip().rstrip("/")
    if not base.startswith(("http://", "https://")):
        raise PaperlessError("Die URL muss mit http:// oder https:// beginnen")
    return base + path

def api_version(cfg):
    """Ausgehandelte API-Version (None = Paperless-Standard)."""
    return _API_VERSION.get(url(cfg, ""))


def request(cfg, method, path, optional=False, what="", **kw):
    """optional=True: Antwort ungeprüft zurückgeben (Endpunkte, die nur Admins sehen o. Ä.).
    Sonst führt jede Antwort außer 2xx zu einer verständlichen Fehlermeldung."""
    base = url(cfg, "")
    r = _send(cfg, method, path, _API_VERSION.get(base), **kw)
    if r.status_code == 406 and base not in _API_VERSION:
        # Paperless lehnt die (fehlende) API-Version ab → unterstützte Version aushandeln
        hv = r.headers.get("X-Api-Version", "")
        ver = _negotiate(cfg, int(hv) if hv.isdigit() else None)
        if ver:
            r = _send(cfg, method, path, ver, **kw)
    if optional or r.status_code < 300:
        return r
    raise PaperlessError(_explain(r, what or f"{method} {path}"))

def _send(cfg, method, path, version, **kw):
    accept = "application/json" + (f"; version={version}" if version else "")
    files = kw.get("files")
    if files:                                      # Datei bei Wiederholung von vorn senden
        for f in files.values():
            if hasattr(f[1], "seek"):
                f[1].seek(0)
    try:
        return requests.request(method, url(cfg, path), timeout=kw.get("timeout", 20),
                                headers={"Authorization": f"Token {cfg.get('token', '')}", "Accept": accept},
                                verify=bool(cfg.get("verify_tls", True)),
                                **{k: v for k, v in kw.items() if k != "timeout"})
    except requests.exceptions.SSLError as exc:
        raise PaperlessError("TLS-Fehler: Das Zertifikat von Paperless wird nicht akzeptiert (selbst signiert, "
                               "abgelaufen oder falscher Hostname). Zertifikat prüfen oder in der Integration "
                               f"„TLS-Zertifikat prüfen“ abschalten. Details: {_short(exc)}")
    except requests.exceptions.ConnectTimeout:
        raise PaperlessError(f"Zeitüberschreitung beim Verbinden mit {url(cfg, '')} – Adresse, Port und "
                               "Firewall prüfen.")
    except requests.exceptions.ReadTimeout:
        raise PaperlessError("Paperless hat nicht rechtzeitig geantwortet (Zeitüberschreitung). Ist der Server "
                               "überlastet oder der Reverse-Proxy-Timeout zu kurz?")
    except requests.exceptions.ConnectionError as exc:
        txt = str(exc)
        if "Name or service not known" in txt or "nodename nor servname" in txt or "NameResolution" in txt:
            hint = "Der Hostname lässt sich nicht auflösen (DNS) – Schreibweise der URL prüfen."
        elif "Connection refused" in txt:
            hint = "Verbindung abgelehnt – läuft Paperless unter diesem Port? http/https vertauscht?"
        else:
            hint = "Netzwerkverbindung fehlgeschlagen."
        raise PaperlessError(f"Paperless unter {url(cfg, '')} nicht erreichbar: {hint} Details: {_short(exc)}")
    except requests.RequestException as exc:
        raise PaperlessError(f"Anfrage an Paperless fehlgeschlagen: {_short(exc)}")

def _negotiate(cfg, first=None):
    """API-Version suchen, die Paperless akzeptiert. Geprüft wird an PROBE – nicht an /api/, denn die
    API-Wurzel beantwortet ab Paperless-ngx 3.x jede Anfrage mit 406, obwohl die Endpunkte funktionieren."""
    base = url(cfg, "")
    order = ([first] if first else []) + [v for v in range(_MAX_API_VERSION, 0, -1) if v != first]
    for ver in order:
        r = _send(cfg, "GET", PROBE, ver)
        if r.status_code == 406:
            continue
        if r.status_code < 300:
            _API_VERSION[base] = ver
            return ver
        return None                                  # anderer Fehler → normale Fehlermeldung
    return None

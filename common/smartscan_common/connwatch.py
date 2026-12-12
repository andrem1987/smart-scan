"""Verbindung zum Controller überwachen – klare, sparsame Meldungen.

Statt bei jedem fehlgeschlagenen Abruf (alle paar Sekunden) eine Zeile zu schreiben:
  * beim ersten Fehler eine verständliche Meldung mit Ursache und Hinweis (ERROR),
  * solange der Fehler anhält, nur alle REMIND Sekunden eine Erinnerung (WARNING),
  * bei Wiederherstellung eine Zeile mit Dauer und Anzahl der Fehlversuche (INFO),
  * beim ersten erfolgreichen Kontakt „Verbunden mit Controller …“.
"""
from __future__ import annotations

import logging
import os
import threading
import time

log = logging.getLogger("smartscan.connection")

REMIND = float(os.environ.get("CONTROLLER_ERROR_LOG_INTERVAL", "300"))


def _dur(s: float) -> str:
    s = int(s)
    if s < 90:
        return f"{s} s"
    if s < 5400:
        return f"{round(s / 60)} min"
    return f"{s / 3600:.1f} h"


def describe(url: str, exc: Exception | None = None, response=None) -> tuple[str, str]:
    """(Kennung, verständliche Meldung) für einen Verbindungsfehler."""
    if response is not None:
        code = response.status_code
        if code in (401, 403):
            return f"auth{code}", (f"Controller {url} lehnt das NODE_TOKEN ab (HTTP {code}) – "
                                   "NODE_TOKEN muss genau dem Wert des Controllers entsprechen")
        if code == 404:
            return "404", (f"Unter {url} antwortet kein smart-scan-Controller (HTTP 404) – CONTROLLER_URL prüfen; "
                           "hinter einem Reverse-Proxy: läuft der Controller-Container?")
        if code in (502, 503, 504):
            return f"proxy{code}", (f"{url} antwortet mit HTTP {code} – der Reverse-Proxy erreicht den Controller nicht "
                                    "(Controller gestoppt oder startet gerade?)")
        return f"http{code}", (f"Unter {url} antwortet kein smart-scan-Controller (HTTP {code}) – "
                               "CONTROLLER_URL prüfen")
    import requests
    text = str(exc or "")
    low = text.lower()
    if isinstance(exc, requests.exceptions.SSLError):
        reason = text
        for marker in ("certificate verify failed", "certificate required", "unknown ca", "bad certificate",
                       "handshake failure", "wrong version number", "hostname mismatch", "doesn't match"):
            if marker in low:
                reason = marker
                break
        hint = ("Server verlangt ein Client-Zertifikat – CONTROLLER_CLIENT_CERT/-KEY prüfen"
                if any(m in low for m in ("certificate required", "unknown ca", "bad certificate", "handshake failure"))
                else "Server-Zertifikat prüfen (ggf. CONTROLLER_CA_BUNDLE setzen)"
                if "verify failed" in low else "Zertifikate prüfen")
        return "tls", f"TLS-Fehler bei {url}: {reason[:160]} – {hint}"
    if isinstance(exc, requests.exceptions.ConnectTimeout):
        return "timeout", f"Zeitüberschreitung beim Verbinden zu {url} – Host nicht erreichbar oder Firewall?"
    if isinstance(exc, requests.exceptions.ReadTimeout):
        return "readtimeout", f"Controller {url} antwortet nicht rechtzeitig (Zeitüberschreitung)"
    if "name or service not known" in low or "nodename nor servname" in low or "failed to resolve" in low \
            or "temporary failure in name resolution" in low or "getaddrinfo" in low:
        return "dns", f"Hostname aus CONTROLLER_URL ({url}) lässt sich nicht auflösen – Schreibweise prüfen"
    if "refused" in low:
        return "refused", f"Verbindung zu {url} abgelehnt – Controller läuft nicht oder falscher Port in CONTROLLER_URL"
    if ("reset by peer" in low or "connection aborted" in low) and url.startswith("https"):
        return "reset", (f"{url} hat die Verbindung getrennt – verlangt der Server ein Client-Zertifikat (mTLS)? "
                         "Dann CONTROLLER_CLIENT_CERT/-KEY setzen")
    if "no route to host" in low or "network is unreachable" in low:
        return "noroute", f"{url} ist im Netzwerk nicht erreichbar (keine Route) – IP-Adresse in CONTROLLER_URL prüfen"
    return "conn", f"Controller {url} nicht erreichbar: {text[:200]}"


class ConnectionWatch:
    def __init__(self, url: str, remind: float = REMIND):
        self.url = url
        self.remind = remind
        self.lock = threading.Lock()
        self.connected_once = False
        self.failing = False
        self.kind = ""
        self.since = 0.0
        self.last_log = 0.0
        self.count = 0

    def ok(self):
        if self.connected_once and not self.failing:
            return   # schneller Weg für den Normalfall
        with self.lock:
            if self.failing:
                log.info("Controller %s wieder erreichbar (nach %s, %d fehlgeschlagene Versuche)",
                         self.url, _dur(time.time() - self.since), self.count)
                self.failing, self.kind, self.count = False, "", 0
            if not self.connected_once:
                self.connected_once = True
                log.info("Verbunden mit Controller %s", self.url)

    def fail(self, exc: Exception | None = None, response=None):
        kind, msg = describe(self.url, exc, response)
        now = time.time()
        with self.lock:
            self.count += 1
            if not self.failing or kind != self.kind:
                if not self.failing:
                    self.since = now
                self.failing, self.kind, self.last_log = True, kind, now
                log.error("%s. Neuer Versuch läuft automatisch; weitere Meldungen höchstens alle %s.", msg,
                          _dur(self.remind))
            elif now - self.last_log >= self.remind:
                self.last_log = now
                log.warning("Controller weiterhin nicht erreichbar seit %s (%d Versuche): %s",
                            _dur(now - self.since), self.count, msg)

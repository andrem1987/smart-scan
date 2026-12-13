"""Paperless-ngx: Verbindung per API-Token, Import von Korrespondenten, Dokumenttypen und Tags,
Upload mit gesetzten Metadaten."""
from __future__ import annotations

import os

import requests

from . import Integration, IntegrationError, register

PAGE = 1000


def _f(name, label, type_="text", **kw):
    return {"name": name, "label": label, "type": type_, **kw}


@register
class Paperless(Integration):
    type = "paperless"
    label = "Paperless-ngx"
    description = ("Dokumente direkt in Paperless-ngx hochladen. Korrespondent, Dokumenttyp und Tags werden aus "
                   "Paperless übernommen und lassen sich vor jedem Scan auswählen – oder gleich neu anlegen.")
    icon = "doc"
    color = "#17541f"
    fields = [
        _f("url", "Paperless-URL", required=True, placeholder="https://paperless.example.de"),
        _f("token", "API-Token", "password", required=True, secret=True,
           help="In Paperless: Benutzermenü → „Mein Profil“ → API-Token erzeugen bzw. kopieren."),
        _f("verify_tls", "TLS-Zertifikat prüfen", "bool", default=True),
    ]
    object_kinds = [
        {"key": "correspondents", "label": "Korrespondenten", "label_one": "Korrespondent", "can_create": True},
        {"key": "document_types", "label": "Dokumenttypen", "label_one": "Dokumenttyp", "can_create": True},
        {"key": "tags", "label": "Tags", "label_one": "Tag", "can_create": True},
    ]
    scan_fields = [
        {"key": "correspondent", "kind": "correspondents", "label": "Korrespondent", "multi": False},
        {"key": "document_type", "kind": "document_types", "label": "Dokumenttyp", "multi": False},
        {"key": "tags", "kind": "tags", "label": "Tags", "multi": True},
    ]
    variables = [
        ("correspondent", "Korrespondent (Paperless)"),
        ("document_type", "Dokumenttyp (Paperless)"),
        ("tags", "Tags, mit Komma getrennt (Paperless)"),
    ]

    # ----------------------------------------------------------- Hilfen
    def _url(self, cfg, path):
        base = (cfg.get("url") or "").strip().rstrip("/")
        if not base.startswith(("http://", "https://")):
            raise IntegrationError("Die URL muss mit http:// oder https:// beginnen")
        return base + path

    def _req(self, cfg, method, path, optional=False, **kw):
        """optional=True: 401/403/404 nicht als Fehler werfen (Endpunkte, die nur Admins sehen o. Ä.)."""
        try:
            r = requests.request(method, self._url(cfg, path), timeout=kw.pop("timeout", 20),
                                 headers={"Authorization": f"Token {cfg.get('token', '')}",
                                          "Accept": "application/json"},
                                 verify=bool(cfg.get("verify_tls", True)), **kw)
        except requests.exceptions.SSLError as exc:
            raise IntegrationError(f"TLS-Fehler – Zertifikat prüfen oder „TLS-Zertifikat prüfen“ abschalten ({exc})")
        except requests.RequestException as exc:
            raise IntegrationError(f"Paperless nicht erreichbar: {exc}")
        if optional:
            return r
        if r.status_code in (401, 403):
            raise IntegrationError("API-Token wird abgelehnt (HTTP %d)" % r.status_code)
        if r.status_code == 404:
            raise IntegrationError("Unter dieser URL antwortet keine Paperless-API (HTTP 404)")
        return r

    def _all(self, cfg, path):
        out, url = [], f"{path}?page_size={PAGE}&ordering=name"
        for _ in range(100):
            r = self._req(cfg, "GET", url)
            if r.status_code != 200:
                raise IntegrationError(f"{path}: HTTP {r.status_code}")
            d = r.json()
            out += d.get("results", [])
            nxt = d.get("next")
            if not nxt:
                break
            url = nxt[nxt.index("/api/"):] if "/api/" in nxt else None
            if not url:
                break
        return out

    # ------------------------------------------------------------ Test
    def test(self, cfg):
        r = self._req(cfg, "GET", "/api/")
        if r.status_code != 200:
            raise IntegrationError(f"HTTP {r.status_code}")
        meta = {"url": cfg["url"].rstrip("/"), "version": r.headers.get("X-Version", ""),
                "api_version": r.headers.get("X-Api-Version", "")}
        ui = self._req(cfg, "GET", "/api/ui_settings/", optional=True)
        if ui.status_code == 200:
            u = ui.json().get("user") or {}
            meta["user"] = u.get("username", "")
            meta["user_name"] = " ".join(x for x in (u.get("first_name"), u.get("last_name")) if x)
            meta["is_superuser"] = bool(u.get("is_superuser"))
        st = self._req(cfg, "GET", "/api/statistics/", optional=True)
        if st.status_code == 200:
            d = st.json()
            meta["documents_total"] = d.get("documents_total")
            meta["documents_inbox"] = d.get("documents_inbox")
            meta["character_count"] = d.get("character_count")
        status = self._req(cfg, "GET", "/api/status/", optional=True)   # nur für Admins in Paperless
        if status.status_code == 200:
            d = status.json()
            meta["server_os"] = d.get("server_os", "")
            store = d.get("storage") or {}
            if store.get("total"):
                meta["storage_total"] = store.get("total")
                meta["storage_available"] = store.get("available")
        return meta

    # ------------------------------------------------------------ Import
    def sync(self, cfg):
        def slim(o, extra=()):
            d = {"id": o["id"], "name": o.get("name", ""), "document_count": o.get("document_count")}
            for k in extra:
                if o.get(k) is not None:
                    d[k] = o[k]
            return d
        return {
            "correspondents": [slim(o, ("last_correspondence",)) for o in self._all(cfg, "/api/correspondents/")],
            "document_types": [slim(o) for o in self._all(cfg, "/api/document_types/")],
            "tags": [slim(o, ("color", "text_color", "is_inbox_tag")) for o in self._all(cfg, "/api/tags/")],
        }

    def create_object(self, cfg, kind, name):
        path = {"correspondents": "/api/correspondents/", "document_types": "/api/document_types/",
                "tags": "/api/tags/"}.get(kind)
        if not path:
            raise IntegrationError("Unbekannte Objektart")
        # matching_algorithm 0 = „Keine“: Paperless ordnet das neue Objekt nicht selbst anderen Dokumenten zu
        r = self._req(cfg, "POST", path, json={"name": name, "matching_algorithm": 0})
        if r.status_code not in (200, 201):
            try:
                err = r.json()
                msg = "; ".join(f"{k}: {', '.join(map(str, v)) if isinstance(v, list) else v}" for k, v in err.items())
            except ValueError:
                msg = r.text[:200]
            raise IntegrationError(f"Anlegen fehlgeschlagen: {msg}")
        o = r.json()
        return {"id": o["id"], "name": o.get("name", name), "document_count": 0,
                **({"color": o["color"], "text_color": o.get("text_color")} if o.get("color") else {})}

    # ------------------------------------------------------------ Upload
    def upload(self, cfg, path, filename, values):
        data: list[tuple[str, str]] = [("title", os.path.splitext(filename)[0])]
        corr = (values.get("correspondent") or {}).get("ids") or []
        dtype = (values.get("document_type") or {}).get("ids") or []
        if corr:
            data.append(("correspondent", str(corr[0])))
        if dtype:
            data.append(("document_type", str(dtype[0])))
        for t in (values.get("tags") or {}).get("ids") or []:
            data.append(("tags", str(t)))
        with open(path, "rb") as fh:
            r = self._req(cfg, "POST", "/api/documents/post_document/", data=data, timeout=300,
                          files={"document": (filename, fh, "application/pdf" if filename.lower().endswith(".pdf")
                                              else "application/octet-stream")})
        if r.status_code not in (200, 202):
            raise IntegrationError(f"Upload fehlgeschlagen (HTTP {r.status_code}): {r.text[:200]}")
        return f"Paperless-Task {r.text.strip().strip(chr(34))[:60]}"

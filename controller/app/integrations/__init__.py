"""Integrationen: benutzerbezogene Verbindungen zu anderen Systemen.

Eine Integration liefert
  * ein Formular (fields) für die Verbindung – Secrets werden verschlüsselt gespeichert,
  * test(cfg) → Metadaten über das Gegenüber (Version, Benutzer, Statistik …),
  * sync(cfg) → importierte Objekte je Art (z. B. Korrespondenten, Dokumenttypen, Tags),
  * create_object(cfg, kind, name) → neues Objekt im Gegenüber anlegen,
  * scan_fields → was vor einem Scan gewählt werden kann (Kachel),
  * variables → zusätzliche Variablen für Dateinamen,
  * upload(cfg, path, filename, values) → fertiges Dokument abliefern.

Neue Integrationen: Klasse von Integration ableiten und mit @register anmelden.
"""
from __future__ import annotations

REGISTRY: dict[str, "Integration"] = {}


class IntegrationError(Exception):
    pass


class Integration:
    type: str = ""
    label: str = ""
    description: str = ""
    icon: str = "plug"
    color: str = "#2c6db5"
    fields: list[dict] = []
    # Objekt-Arten, die importiert werden: [{key, label, label_one, multi, can_create}]
    object_kinds: list[dict] = []
    # Auswahl vor dem Scan (Kachel): [{key, kind, label, multi}]
    scan_fields: list[dict] = []
    # Zusätzliche Dateinamen-Variablen: [(name, Beschreibung)]
    variables: list[tuple[str, str]] = []

    def test(self, cfg: dict) -> dict:
        raise NotImplementedError

    def sync(self, cfg: dict) -> dict:
        raise NotImplementedError

    def create_object(self, cfg: dict, kind: str, name: str) -> dict:
        raise IntegrationError("Anlegen wird nicht unterstützt")

    def upload(self, cfg: dict, path: str, filename: str, values: dict) -> str:
        raise NotImplementedError

    def secret_fields(self) -> set[str]:
        return {f["name"] for f in self.fields if f.get("secret")}

    def schema(self) -> dict:
        return {"type": self.type, "label": self.label, "description": self.description, "icon": self.icon,
                "color": self.color, "fields": self.fields, "object_kinds": self.object_kinds,
                "scan_fields": self.scan_fields,
                "variables": [{"name": n, "desc": d} for n, d in self.variables]}


def register(cls):
    REGISTRY[cls.type] = cls()
    return cls


def get(t: str) -> Integration:
    if t not in REGISTRY:
        raise IntegrationError(f"Unbekannte Integration {t}")
    return REGISTRY[t]


def schemas() -> list[dict]:
    return [i.schema() for i in REGISTRY.values()]


def resolve_values(integ, values: dict) -> dict:
    """Gewählte IDs → {key: {ids, names}} anhand der importierten Objekte (für Dateinamen und Anzeige)."""
    impl = get(integ.type)
    objs = integ.objects or {}
    out = {}
    for f in impl.scan_fields:
        raw = values.get(f["key"])
        ids = [x for x in (raw if isinstance(raw, list) else [raw]) if x not in (None, "", 0)]
        names = []
        for i in ids:
            hit = next((o for o in objs.get(f["kind"], []) if o.get("id") == i), None)
            names.append(hit["name"] if hit else f"#{i}")
        out[f["key"]] = {"ids": ids, "names": names}
    return out


from . import paperless  # noqa: E402,F401  (registriert sich)

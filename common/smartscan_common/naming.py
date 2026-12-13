"""Dateinamen- und Ordner-Vorlagen.

Python-format-Syntax, d. h. Variablen in geschweiften Klammern, optional mit
Formatangabe: ``{now:%d.%m.%Y}``, ``{seq:05d}``, ``{page:03d}``, ``{title:.30}``.
Die Dateiendung wird je nach Exportformat automatisch angehängt.
"""
from __future__ import annotations

import re
from datetime import datetime

_UNSAFE = re.compile(r'[\\:*?"<>|\x00-\x1f]')
WEEKDAYS = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
          "November", "Dezember"]
KNOWN_EXT = (".pdf", ".tif", ".tiff", ".jpg", ".jpeg", ".png", ".txt", ".zip")

# (Variable, Beschreibung, Gruppe) – wird in der Weboberfläche als Auswahl angezeigt
VARIABLES = [
    ("date", "Datum 2026-12-11", "Datum & Zeit"),
    ("time", "Uhrzeit 104812", "Datum & Zeit"),
    ("year", "Jahr 2026", "Datum & Zeit"),
    ("month", "Monat 12", "Datum & Zeit"),
    ("month_name", "Monatsname Dezember", "Datum & Zeit"),
    ("day", "Tag 11", "Datum & Zeit"),
    ("weekday", "Wochentag Freitag", "Datum & Zeit"),
    ("kw", "Kalenderwoche 50", "Datum & Zeit"),
    ("hour", "Stunde 10", "Datum & Zeit"),
    ("minute", "Minute 48", "Datum & Zeit"),
    ("second", "Sekunde 12", "Datum & Zeit"),
    ("now:%d.%m.%Y_%H-%M", "freies Datumsformat (strftime)", "Datum & Zeit"),
    ("profile", "Profilname", "Scan"),
    ("scanner", "Scannername", "Scan"),
    ("agent", "Agent / Standort", "Scan"),
    ("source", "Auslöser: web, taste, offline", "Scan"),
    ("button", "Taste: scan, email …", "Scan"),
    ("function", "Funktionsnummer am Display", "Scan"),
    ("color", "Farbmodus: sw, grau, farbe, auto", "Scan"),
    ("dpi", "Auflösung 300", "Scan"),
    ("title", "erste Textzeile laut OCR", "Dokument"),
    ("pages", "Seitenzahl des Dokuments", "Dokument"),
    ("n", "Dokumentnummer (bei Aufteilung)", "Dokument"),
    ("page:03d", "Seitennummer (nur Einzelseiten-Export)", "Dokument"),
    ("seq:05d", "fortlaufende Nummer je Profil", "Dokument"),
    ("job", "Job-ID (8 Zeichen)", "Dokument"),
]

COLOR_NAMES = {"bw": "sw", "gray": "grau", "color": "farbe", "auto": "auto", "lineart": "sw", "halftone": "raster"}
SOURCE_NAMES = {"web": "web", "button": "taste", "button-offline": "offline", "upload": "upload"}


def sanitize_component(value: str) -> str:
    value = _UNSAFE.sub("_", str(value)).strip()
    return value.strip(".") or "_"


def context(*, now: datetime, profile: str = "", scanner: str = "", job: str = "", pages: int = 0, n: int = 1,
            page: int | None = None, agent: str = "", source: str = "", button: str = "", function=None,
            color: str = "", dpi: int = 0, seq: int = 0, title: str = "", extra: dict | None = None) -> dict:
    iso = now.isocalendar()
    # Variablen aus einer Integration (z. B. {correspondent}) – leer bleibt leer
    ext = {k: sanitize_component(v) if v not in (None, "") else "" for k, v in (extra or {}).items()}
    return {**ext,
        "now": now,
        "date": now.strftime("%Y-%m-%d"), "time": now.strftime("%H%M%S"),
        "year": now.strftime("%Y"), "month": now.strftime("%m"), "day": now.strftime("%d"),
        "month_name": MONTHS[now.month - 1], "weekday": WEEKDAYS[now.weekday()], "kw": f"{iso[1]:02d}",
        "hour": now.strftime("%H"), "minute": now.strftime("%M"), "second": now.strftime("%S"),
        "profile": sanitize_component(profile), "scanner": sanitize_component(scanner),
        "agent": sanitize_component(agent) if agent else "",
        "source": SOURCE_NAMES.get(source, source), "button": button or "",
        "function": "" if function is None else function,
        "color": COLOR_NAMES.get(color, color), "dpi": dpi,
        "title": sanitize_component(title) if title else "dokument",
        "job": (job or "")[:8], "pages": pages, "n": n, "page": page if page is not None else 1, "seq": seq,
    }


def render(template: str, **kw) -> str:
    """Vorlage → relativer Pfad (``/`` bleibt als Ordnertrenner erhalten)."""
    ctx = context(**kw)
    try:
        out = template.format(**ctx)
    except (KeyError, IndexError, ValueError, AttributeError) as exc:
        raise ValueError(f"Ungültige Vorlage „{template}“: {exc}") from exc
    parts = [sanitize_component(p) for p in out.replace("\\", "/").split("/") if p not in ("", ".", "..")]
    return "/".join(parts)


def render_basename(template: str, **kw) -> str:
    """Dateiname ohne Endung (eine angegebene bekannte Endung wird entfernt)."""
    name = render(template or "{date}_{time}_{profile}", **kw).replace("/", "_")
    for ext in KNOWN_EXT:
        if name.lower().endswith(ext):
            name = name[: -len(ext)]
            break
    return name[:200] or "scan"


def render_filename(template: str, ext: str = "pdf", **kw) -> str:
    return f"{render_basename(template, **kw)}.{ext}"


def uses(template: str, var: str) -> bool:
    return re.search(r"\{" + re.escape(var) + r"(?::[^}]*)?\}", template or "") is not None

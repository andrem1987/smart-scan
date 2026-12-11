"""Dateinamen- und Pfad-Vorlagen.

Verfügbare Platzhalter (Python-format-Syntax):
  {now}         Zeitpunkt des Scans, mit Formatangabe nutzbar: {now:%Y-%m-%d_%H%M%S}
  {date}        2026-12-11
  {time}        104812
  {year} {month} {day}
  {profile}     Profilname
  {scanner}     Scannername
  {job}         Kurz-ID des Jobs (8 Zeichen)
  {pages}       Seitenanzahl des Dokuments
  {n}           laufende Dokumentnummer (bei Trennblatt-Aufteilung), sonst 1
"""
from __future__ import annotations

import re
from datetime import datetime

_UNSAFE = re.compile(r'[\\:*?"<>|\x00-\x1f]')


def sanitize_component(value: str) -> str:
    value = _UNSAFE.sub("_", value).strip()
    return value.strip(".") or "_"


def render(template: str, *, now: datetime, profile: str = "", scanner: str = "",
           job: str = "", pages: int = 0, n: int = 1) -> str:
    ctx = {
        "now": now,
        "date": now.strftime("%Y-%m-%d"),
        "time": now.strftime("%H%M%S"),
        "year": now.strftime("%Y"),
        "month": now.strftime("%m"),
        "day": now.strftime("%d"),
        "profile": sanitize_component(profile),
        "scanner": sanitize_component(scanner),
        "job": job[:8],
        "pages": pages,
        "n": n,
    }
    try:
        out = template.format(**ctx)
    except (KeyError, IndexError, ValueError) as exc:
        raise ValueError(f"Ungültige Vorlage '{template}': {exc}") from exc
    # Pfad-Komponenten einzeln säubern, "/" bleibt als Trenner erhalten
    parts = [sanitize_component(p) for p in out.replace("\\", "/").split("/") if p not in ("", ".", "..")]
    return "/".join(parts)


def render_filename(template: str, **kw) -> str:
    name = render(template, **kw).replace("/", "_")
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    return name

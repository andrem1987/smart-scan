"""Profil-Standardwerte und Vorlagen.

Die Fujitsu-Vorgaben basieren auf dem bisherigen scanbd-Script, wurden aber
überarbeitet (siehe docs/fujitsu-fi-6130.md):

* ``swskip`` wird nicht mehr genutzt – die eigene Leerseitenerkennung im
  Processor ignoriert Lochungen, Randschatten und Durchscheinen.
* „S/W“ wird standardmäßig in Graustufen gescannt und im Processor mit
  Hintergrundausgleich binarisiert (bessere OCR, kaum Durchscheinen,
  Lochungen auf der Rückseite erscheinen nicht mehr als schwarze Flecken).
  Hardware-Lineart bleibt als Option erhalten.
* Helligkeit/Kontrast 0 (Bereich −127…127); die Normalisierung übernimmt
  der Processor. Für Hardware-Lineart ist ``threshold`` die wichtigere Größe.
* ``buffermode=On`` (Seiten werden im Scanner zwischengespeichert → zügigerer
  Einzug), ``prepick=On``, ``df-action=Stop`` (Ultraschall-Doppeleinzug stoppt
  statt still eine Seite zu verlieren).
"""
from __future__ import annotations

import copy

DEFAULT_SETTINGS = {
    "scan": {
        "color": "bw",              # bw | gray | color | auto | lineart | halftone
        "resolution": 300,
        "duplex": "auto",           # simplex | duplex | auto
        "paper": "A4",              # A4 | A5 | A6 | Letter | Legal | auto
        "extra_length_mm": 10,
        "fit_format": True,         # Ergebnis exakt auf das Papierformat bringen (Zugabe wieder entfernen)      # Zugabe unten bei festen Formaten (Einzug ist nie millimetergenau)
        "auto_length": True,        # Papierende vom Scanner erkennen lassen (ald), wenn verfügbar
        "brightness": 0,
        "contrast": 0,
        "threshold": None,          # nur Hardware-Lineart
        "device_options": {         # werden nur gesetzt, wenn der Scanner sie kennt
            "prepick": "On",
            "buffermode": "On",
            "sleeptimer": 5,
            "df-action": "Stop",
        },
        "extra_args": "",
    },
    "blank": {
        "sensitivity": "normal",    # niedrig | normal | hoch
        "check_fronts": False,
        "margin_mm": 4,
        "remove_holes": True,
        "ocr_verify": True,
        "ink_ratio": None,
        "block_density": None,
        "text_components": None,
    },
    "processing": {
        "ocr": True,
        "languages": "deu+eng",
        "edges": True,
        "white_balance": True,
        "background": "normal",     # Hintergrund aufhellen / Durchscheinen ausblenden: aus | leicht | normal | stark      # Farbstich (z. B. blau) bei Farbscans automatisch entfernen              # Scannerhintergrund an den Blatträndern entfernen
        "deskew": True,
        "rotate": True,
        "clean": False,
        "pdfa": True,
        "optimize": 1,
        "jpeg_quality": 80,
        "compression": "normal",    # Dateigröße: normal | klein | minimal
        "auto_gray": True,          # Farbmodus automatisch: Graustufen-Seiten zulassen (sonst nur Farbe/S/W)
        "split": "none",            # none | blank_sheet
    },
    "output": {
        "filename": "{date}_{time}_{profile}",
        "formats": ["pdf"],         # pdf | tiff | jpg | png | txt
        "zip_pages": False,         # Einzelseiten (jpg/png) als ZIP bündeln
        "review": False,            # vor dem Ablegen prüfen (Seiten drehen/entfernen/umsortieren/teilen, dann freigeben)
        "targets": [],              # [{target_id, path}]
    },
}

EXPORT_FORMATS = ("pdf", "tiff", "jpg", "png", "txt")
PAPER_SIZES = {"A4": (210, 297), "A5": (148, 210), "A6": (105, 148), "Letter": (215.9, 279.4),
               "Legal": (215.9, 355.6)}


def merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and k != "device_options":
            out[k] = merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def normalize(settings: dict) -> dict:
    s = merge(DEFAULT_SETTINGS, settings or {})
    sc = s["scan"]
    sc["resolution"] = int(sc.get("resolution") or 300)
    sc["extra_length_mm"] = max(0.0, min(50.0, float(sc.get("extra_length_mm") if sc.get("extra_length_mm") not in (None, "") else 10)))
    sc["auto_length"] = bool(sc.get("auto_length", True))
    sc["fit_format"] = bool(sc.get("fit_format", True))
    s["processing"].pop("holes", None)   # „Lochungen entfernen“ gibt es nicht mehr (zu viele Fehltreffer)
    if s["processing"].get("compression") not in ("normal", "klein", "minimal"):
        s["processing"]["compression"] = "normal"
    s["processing"]["auto_gray"] = bool(s["processing"].get("auto_gray", True))
    if s["processing"].get("background") not in ("aus", "leicht", "normal", "stark"):
        s["processing"]["background"] = "normal"
    if not isinstance(s.get("preset"), str) or not s.get("preset"):
        s.pop("preset", None)
    for k in ("brightness", "contrast"):
        sc[k] = max(-127, min(127, int(sc.get(k) or 0)))
    if sc["color"] not in ("bw", "gray", "color", "auto", "lineart", "halftone"):
        raise ValueError("Ungültiger Farbmodus")
    if sc["duplex"] not in ("simplex", "duplex", "auto"):
        raise ValueError("Ungültiger Duplex-Modus")
    if sc["paper"] not in (*PAPER_SIZES, "auto"):
        raise ValueError("Ungültiges Papierformat")
    out = s["output"]
    out["formats"] = [f for f in dict.fromkeys(out.get("formats") or []) if f in EXPORT_FORMATS] or ["pdf"]
    out["zip_pages"] = bool(out.get("zip_pages"))
    out["review"] = bool(out.get("review"))
    return s


def preset_key(name: str) -> str:
    import re
    t = name.lower().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue").replace("ß", "ss")
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")


def presets() -> list[dict]:
    def p(name, desc, key=None, **scan_proc):
        key = key or preset_key(name)
        s = merge(DEFAULT_SETTINGS, scan_proc)
        s["preset"] = key   # Herkunft merken: Vorlage lässt sich später wieder entfernen
        return {"key": key, "name": name, "description": desc, "settings": s}

    return [
        p("S/W Dokument", "Text-Dokumente, Schwarz/Weiß, Rückseite automatisch erkennen (bisher Funktion 1).",
          scan={"color": "bw"}),
        p("Farbe", "Farbdokumente, Rückseite automatisch erkennen (bisher Funktion 2).",
          scan={"color": "color"}),
        p("Graustufen", "Graustufen, Rückseite automatisch erkennen (bisher Funktion 3).",
          scan={"color": "gray"}),
        p("Automatisch (kleinste Datei)",
          "Scannt in Farbe und entscheidet je Seite: Farbe nur, wo wirklich Farbe ist (Logo, Stempel, Textmarker, "
          "Foto), sonst Graustufen oder Schwarz/Weiß. Dazu kleine Dateigröße – ideal für gemischte Stapel.",
          scan={"color": "auto"}, processing={"compression": "klein"}),
        p("DMS-Archiv",
          "Für die Ablage im Dokumentenmanagement (z. B. Paperless-ngx): Graustufen 300 dpi, durchsuchbares PDF/A, "
          "verlustfreie Optimierung, Rückseiten erkennen mit hoher Empfindlichkeit (im Zweifel behalten), "
          "Doppeleinzug stoppt. Für farbige Stempel/Markierungen auf „Farbe“ umstellen.",
          scan={"color": "gray", "resolution": 300, "duplex": "auto", "paper": "A4"},
          blank={"sensitivity": "hoch", "ocr_verify": True, "remove_holes": True},
          processing={"ocr": True, "languages": "deu+eng", "deskew": True, "rotate": True, "clean": False, "background": "leicht",
                      "pdfa": True, "optimize": 1, "jpeg_quality": 85, "split": "none"},
          output={"filename": "{date}_{title:.50}", "formats": ["pdf"]}),
        p("Halbton (Diffusion)",
          "Schwarz/Weiß mit Rasterung durch den Scanner, Fehlerdiffusion (fein verteilte, körnige Punkte) – "
          "gut für Fotos und Grafiken in S/W. Für reinen Text ist „S/W Dokument“ besser.",
          scan={"color": "halftone", "device_options": {
              **DEFAULT_SETTINGS["scan"]["device_options"],
              "ht-type": "Diffusion",
          }}),
        # Schlüssel bleibt „kreuzschraffur-dither“, damit bereits hinzugefügte Profile weiter als Vorlage erkannt werden
        p("Kreuzschraffur",
          "Schwarz/Weiß direkt vom Scanner (Lineart, harte Schwelle) – kleine Dateien, schnell. Kann der Scanner "
          "kein Lineart, wird in Graustufen gescannt und der Processor macht daraus S/W.",
          key="kreuzschraffur-dither",
          scan={"color": "lineart"}),
        p("S/W Stapel mit Trennblatt", "Mehrere Dokumente auf einmal; ein komplett leeres Blatt trennt die Dokumente.",
          scan={"color": "bw"}, processing={"split": "blank_sheet"}),
        p("Belege / Auto-Länge", "Kassenbons und Formate ungleich A4 – Papierlänge wird automatisch erkannt (bisher Funktion 5).",
          scan={"color": "gray", "paper": "auto"}),
        p("Nur Vorderseite S/W", "Explizit einseitig, keine Rückseitenerkennung.",
          scan={"color": "bw", "duplex": "simplex"}),
    ]

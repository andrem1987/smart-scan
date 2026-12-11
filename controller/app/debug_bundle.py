"""Debug-Pakete für die Optimierung der Leerseitenerkennung mit Claude.

Das ZIP enthält alles, was zur Analyse nötig ist: Profil, Scan-Befehl,
Kennzahlen jeder Seite, die Analyse-Overlays, das Feedback aus der
Weboberfläche und (wahlweise) verkleinerte bzw. verpixelte Seitenbilder.
"""
from __future__ import annotations

import io
import json
import os
import zipfile
from datetime import datetime

from PIL import Image

from smartscan_common import VERSION

from .db import Job, Page
from .services import job_dir

README = """# smart-scan Debug-Paket

Dieses Paket wurde von smart-scan {version} am {created} erzeugt.

## Bitte an Claude

Ich nutze smart-scan (Docker, SANE, eigener Leerseitenerkennung in
`processor/smartscan_processor/blank.py`, Algorithmus-Version {algo}).
Die Rückseiten-Erkennung hat bei den folgenden Seiten falsch entschieden
(siehe `feedback` in `pages.json`). Bitte

1. analysiere die Kennzahlen (`metrics`) und Overlays (`overlays/`) der
   betroffenen Seiten,
2. erkläre, warum die Entscheidung falsch war,
3. schlage geänderte Schwellwerte für das Profil vor und – falls nötig –
   eine Anpassung des Algorithmus (als Patch für `blank.py`).

## Inhalt

- `jobs.json`  – Job-, Profil- und Scan-Informationen (ohne Zugangsdaten)
- `pages.json` – pro Seite: Entscheidung, Begründung, Kennzahlen, Feedback
- `overlays/`  – Analysebild: rot = gezählter Inhalt, blau = erkannte Lochung,
                 grauer Rahmen = ignorierter Rand
- `pages/`     – Seitenbilder (Modus: {images})

Legende der Kennzahlen:
- `ink_ratio`: Anteil Inhaltspixel an der geprüften Fläche
- `block_density`: höchste Dichte in einem 10×10-mm-Fenster
- `text_components`: Anzahl textähnlicher Flächen (1–12 mm hoch)
- `holes`: erkannte Lochungen, `edge_artifacts`: ignorierte Randlinien

Eine Seite gilt als *beschrieben*, sobald EINE Kennzahl ihren Schwellwert
erreicht (Schwellwerte siehe `analysis.params` in `jobs.json`).
"""


def _image(path: str, mode: str) -> bytes | None:
    if mode == "none" or not os.path.exists(path):
        return None
    im = Image.open(path)
    im.load()
    if im.mode not in ("L", "RGB"):
        im = im.convert("L") if im.mode in ("1", "I;16", "I") else im.convert("RGB")
    w, h = im.size
    f = 1000 / max(w, h)
    im = im.resize((max(1, int(w * f)), max(1, int(h * f))), Image.LANCZOS)
    if mode == "pixelated":
        # Struktur bleibt erkennbar, Text ist nicht mehr lesbar
        small = im.resize((max(1, im.width // 14), max(1, im.height // 14)), Image.BILINEAR)
        im = small.resize(im.size, Image.NEAREST)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=80)
    return buf.getvalue()


def _job_info(job: Job, scanner_options: list | None) -> dict:
    settings = json.loads(json.dumps(job.settings))
    for t in settings.get("output", {}).get("targets", []):
        t.pop("config", None)
    return {
        "id": job.id, "created_at": job.created_at.isoformat(), "state": job.state, "error": job.error,
        "scanner": job.scanner_name, "profile": job.profile_name, "source": job.source, "trigger": job.trigger,
        "settings": settings, "scan_info": job.scan_info, "analysis": job.analysis,
        "page_count": job.page_count, "pages_kept": job.pages_kept,
        "events": [{"ts": e.ts.isoformat(), "level": e.level, "step": e.step, "message": e.message}
                   for e in job.events][-200:],
        "scanner_options": scanner_options,
    }


def build(jobs: list[Job], images: str = "pixelated", only_feedback: bool = False,
          options_lookup=None) -> bytes:
    buf = io.BytesIO()
    pages_out = []
    algo = "?"
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("jobs.json", json.dumps([_job_info(j, options_lookup(j) if options_lookup else None)
                                            for j in jobs], indent=2, ensure_ascii=False, default=str))
        for job in jobs:
            algo = (job.analysis or {}).get("algorithm", algo)
            for p in job.pages:
                if only_feedback and not p.feedback:
                    continue
                pages_out.append(_page_entry(job, p))
                prefix = f"{job.id[:8]}_p{p.index:03d}"
                ov = os.path.join(job_dir(job.id), "preview", f"overlay_{p.index}.jpg")
                if os.path.exists(ov):
                    z.write(ov, f"overlays/{prefix}.jpg")
                raw = os.path.join(job_dir(job.id), "raw", p.filename)
                if not os.path.exists(raw):
                    raw = os.path.join(job_dir(job.id), "preview", f"thumb_{p.index}.jpg")
                data = _image(raw, images)
                if data:
                    z.writestr(f"pages/{prefix}.jpg", data)
        z.writestr("pages.json", json.dumps(pages_out, indent=2, ensure_ascii=False, default=str))
        z.writestr("README_CLAUDE.md", README.format(version=VERSION, created=datetime.now().isoformat(timespec="seconds"),
                                                     algo=algo, images=images))
    return buf.getvalue()


def _page_entry(job: Job, p: Page) -> dict:
    a = p.analysis or {}
    return {
        "job": job.id[:8], "index": p.index, "side": p.side, "sheet": p.sheet,
        "analysed": a.get("analysed"), "decision_blank": a.get("blank"), "uncertain": a.get("uncertain"),
        "kept": a.get("keep"), "reason": a.get("reason"), "metrics": a.get("metrics"), "holes": a.get("holes"),
        "override": p.override, "feedback": p.feedback,
    }

"""Übersetzt Profil-Einstellungen in einen scanimage-Aufruf – passend zu den
Optionen, die das jeweilige Gerät tatsächlich anbietet."""
from __future__ import annotations

import re
import shlex

PAPER = {"A4": (210, 297), "A5": (148, 210), "A6": (105, 148), "Letter": (215.9, 279.4), "Legal": (215.9, 355.6)}

MODE_ALIASES = {
    "bw": ["Gray", "Grayscale", "Gray[8]", "True Gray"],      # S/W: Graustufen scannen, Processor binarisiert
    "gray": ["Gray", "Grayscale", "Gray[8]", "True Gray"],
    "color": ["Color", "24bit Color", "Color[24]"],
    "auto": ["Color", "24bit Color", "Color[24]"],      # automatisch: in Farbe scannen, Processor entscheidet je Seite
    "lineart": ["Lineart", "Binary", "Black & White", "Lineart[1]"],
    "halftone": ["Halftone", "Dithered"],
}
# Kann ein Scanner einen Farbmodus nicht, wird ersatzweise so gescannt – der Processor macht daraus
# das gewünschte Ergebnis (Graustufen → S/W per Binarisierung, Farbe → Graustufen).
MODE_FALLBACK = {"lineart": ["bw", "color"], "halftone": ["bw", "color"], "bw": ["color"],
                 "gray": ["color"], "color": ["gray"], "auto": ["gray"]}
MODE_LABEL = {"bw": "Graustufen (S/W macht der Processor)", "gray": "Graustufen", "color": "Farbe",
              "auto": "Farbe (Farbmodus je Seite automatisch)",
              "lineart": "Lineart", "halftone": "Halbton"}
# Optionen, die der Treiber nur in einem bestimmten Farbmodus freischaltet. In anderen Modi
# meldet SANE sie als inaktiv, und scanimage bricht beim Setzen ab („attempted to set inactive option“).
MODE_ONLY = {"ht-type": {"halftone"}, "ht-pattern": {"halftone"}, "threshold": {"lineart"},
             "threshold-curve": {"lineart"}, "variance": {"lineart"}, "smoothing": {"lineart", "halftone"}}
INACTIVE_RE = re.compile(r"attempted to set inactive option ([\w-]+)")


def strip_option(cmd: list[str], name: str) -> list[str]:
    """Option --name (mit Wert) aus einem scanimage-Befehl entfernen."""
    out, skip = [], False
    for c in cmd:
        if skip:
            skip = False
            continue
        if c == f"--{name}":
            skip = True
            continue
        if c.startswith(f"--{name}="):
            continue
        out.append(c)
    return out


def inactive_option(stderr: str) -> str | None:
    m = INACTIVE_RE.search(stderr or "")
    return m.group(1) if m else None


SRC_DUPLEX = ["ADF Duplex", "Duplex", "ADF Duplex/Both", "Automatic Document Feeder Duplex"]
SRC_SIMPLEX = ["ADF Front", "ADF", "Automatic Document Feeder", "ADF Simplex", "Document Feeder"]


def _pick(choices: list, wanted: list[str]):
    lower = {str(c).lower(): c for c in choices}
    for w in wanted:
        if w.lower() in lower:
            return lower[w.lower()]
    for w in wanted:
        for c in choices:
            if w.lower() in str(c).lower():
                return c
    return None


def _fmt(v) -> str:
    if isinstance(v, float):
        return f"{v:.3f}".rstrip("0").rstrip(".")
    return str(v)


def _clamp(o: dict, v: float) -> float:
    r = o.get("range")
    if r:
        v = max(r["min"], min(r["max"], v))
    return v


def build(device: str, scan: dict, options: list[dict], out_pattern: str, fmt: str = "png"
          ) -> tuple[list[str], list[str], dict]:
    """→ (Befehl, Warnungen, Infos). fmt: png (kleiner Upload, mehr CPU) oder tiff (kaum CPU, z. B. Pi 2)."""
    opts = {o["name"]: o for o in options if o.get("name")}
    cmd = ["scanimage", "-d", device, f"--format={fmt}", f"--batch={out_pattern}", "--batch-print"]
    warn: list[str] = []
    info: dict = {}

    def has(name):
        return name in opts

    def setopt(name, value):
        o = opts[name]
        if o["type"] == "bool":
            cmd.append(f"--{name}={'yes' if value in (True, 'yes', 'true', 1, '1', 'on', 'On') else 'no'}")
            return
        if "choices" in o and o["choices"] and o["type"] == "string":
            m = _pick(o["choices"], [str(value)])
            if m is None:
                warn.append(f"Wert „{value}“ für --{name} nicht erlaubt ({', '.join(map(str, o['choices']))})")
                return
            value = m
        elif o["type"] in ("int", "fixed"):
            try:
                value = _clamp(o, float(value))
                value = int(round(value)) if o["type"] == "int" else value
            except (TypeError, ValueError):
                warn.append(f"Ungültiger Zahlenwert {value} für --{name}")
                return
        short = {"tl-x": "-l", "tl-y": "-t"}.get(name)
        if short:
            cmd.extend([short, _fmt(value)])
        else:
            cmd.extend([f"--{name}", _fmt(value)])

    # Farbmodus
    color = scan.get("color", "bw")
    if has("mode"):
        choices = opts["mode"].get("choices") or []
        m = _pick(choices, MODE_ALIASES.get(color, ["Gray"]))
        if m is None:
            for fb in MODE_FALLBACK.get(color, []):
                m = _pick(choices, MODE_ALIASES[fb])
                if m is not None:
                    warn.append(f"Farbmodus {MODE_LABEL.get(color, color)} kennt das Gerät nicht – "
                                f"es wird in {MODE_LABEL[fb]} gescannt")
                    info["mode_fallback"] = {"wanted": color, "used": fb}
                    color = fb   # gerätespezifische Optionen (ht-type, threshold …) passen dann nicht mehr
                    break
            else:
                warn.append(f"Farbmodus {MODE_LABEL.get(color, color)} wird vom Gerät nicht unterstützt "
                            f"(verfügbar: {', '.join(map(str, choices))})")
        if m is not None:
            cmd += ["--mode", str(m)]
            info["mode"] = m

    # Quelle / Duplex
    duplex = scan.get("duplex", "auto")
    if has("source"):
        m = _pick(opts["source"].get("choices") or [], SRC_DUPLEX if duplex in ("duplex", "auto") else SRC_SIMPLEX)
        if m is None and duplex in ("duplex", "auto"):
            warn.append("Gerät kann kein Duplex – es wird nur die Vorderseite gescannt")
            m = _pick(opts["source"].get("choices") or [], SRC_SIMPLEX)
            duplex = "simplex"
        if m is not None:
            cmd += ["--source", str(m)]
            info["source"] = m
    info["duplex"] = duplex

    # Auflösung
    res = int(scan.get("resolution") or 300)
    if has("resolution"):
        o = opts["resolution"]
        if o.get("choices"):
            res = min(o["choices"], key=lambda c: abs(float(c) - res))
        else:
            res = _clamp(o, res)
        cmd += ["--resolution", _fmt(int(res))]
    info["resolution"] = int(res)

    # Papierformat / automatische Länge
    paper = scan.get("paper", "A4")
    # Wichtig: scanimage begrenzt -x/-y auf den Bereich, den das Gerät beim Programmstart meldet
    # (Fujitsu-Standard: Letter, 279,4 mm) – größere Werte werden still gekürzt. Geräte mit
    # page-width/page-height (Einzugscanner) führen den Scanbereich selbst mit, wenn nur die
    # Papiergröße gesetzt wird. Dort deshalb KEIN -l/-t/-x/-y übergeben.
    tracks_page = has("page-height") and has("page-width")
    if paper == "auto":
        if has("ald"):
            setopt("ald", True)
            info["auto_length"] = True
        else:
            warn.append("Gerät kennt keine automatische Längenerkennung (ald)")
        for n in ("page-width", "page-height"):
            if has(n) and opts[n].get("range"):
                setopt(n, opts[n]["range"]["max"])
        if has("swcrop"):
            setopt("swcrop", True)
        if not tracks_page:
            for n, flag in (("br-x", "-x"), ("br-y", "-y")):
                if has(n) and opts[n].get("range"):
                    cmd += [flag, _fmt(opts[n]["range"]["max"])]
    else:
        w, h = PAPER.get(paper, PAPER["A4"])
        # Zugabe unten: Blätter laufen nie millimetergenau ein – exakt 297 mm schneidet unten ab.
        extra = float(scan.get("extra_length_mm", 10) or 0)
        auto_len = scan.get("auto_length", True) and has("ald")
        if auto_len:
            setopt("ald", True)   # Scanner erkennt das Papierende → keine Zugabe-Leerfläche, nichts abgeschnitten
            info["auto_length"] = True
        h_scan = h + extra
        if has("page-width"):
            setopt("page-width", w)
        if has("page-height"):
            setopt("page-height", h_scan)
        if not tracks_page:   # Flachbett u. ä.: Scanbereich direkt setzen
            if has("tl-x"):
                setopt("tl-x", 0)
                setopt("tl-y", 0)
            if has("br-x"):
                cmd += ["-x", _fmt(_clamp(opts["br-x"], w))]
            if has("br-y"):
                cmd += ["-y", _fmt(_clamp(opts["br-y"], h_scan))]
        info["scan_height_mm"] = h_scan

    # Helligkeit / Kontrast / Schwelle
    for name in ("brightness", "contrast"):
        v = scan.get(name)
        if v not in (None, "", 0) and has(name):
            setopt(name, v)
    if color == "lineart" and scan.get("threshold") not in (None, "") and has("threshold"):
        setopt("threshold", scan["threshold"])

    # Geräte-spezifische Optionen (nur wenn vorhanden)
    for name, value in (scan.get("device_options") or {}).items():
        if value in (None, ""):
            continue
        if name == "swskip":
            warn.append("swskip wird ignoriert – die Leerseitenerkennung übernimmt der Processor")
            continue
        if name in MODE_ONLY and color not in MODE_ONLY[name]:
            info.setdefault("skipped_options", []).append(f"{name} (nur im Modus {'/'.join(sorted(MODE_ONLY[name]))})")
            continue
        if has(name):
            setopt(name, value)
        else:
            info.setdefault("skipped_options", []).append(name)

    if scan.get("extra_args"):
        cmd += shlex.split(scan["extra_args"])
    info["format"] = fmt
    if info.get("auto_length") and fmt == "png":
        # Bei automatischer Längenerkennung ist die Seitenlänge vorab unbekannt; scanimage bricht
        # dann beim PNG-Schreiben ab („libpng error: No IDATs written“). TIFF kann das.
        cmd = [("--format=tiff" if c == "--format=png" else
                (c[:-4] + ".tif" if c.startswith("--batch=") and c.endswith(".png") else c)) for c in cmd]
        info["format"] = "tiff"
    return cmd, warn, info

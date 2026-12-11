"""Leerseitenerkennung mit Maskierung von Lochungen, Randschatten und Durchscheinen.

Warum nicht das ``swskip`` des SANE-Fujitsu-Backends?
  ``sanei_magic_isBlank2`` teilt die Seite in 1/2-Zoll-Blöcke und wertet die
  Seite als beschrieben, sobald *ein einziger* Block den Schwellwert
  überschreitet. Ein schwarz dargestelltes Lochungsloch (Ø ≈ 6 mm) füllt
  ≈ 18 % eines solchen Blocks – weit über üblichen Werten wie 8 %. Außerdem
  ignoriert das Backend nur den linken und oberen Rand; Löcher liegen auf der
  Rückseite aber rechts. Deshalb scannen wir immer komplett duplex und
  entscheiden hier selbst.

Ablauf (auf 150 dpi heruntergerechnet, damit es auch auf einem Pi schnell ist):
  1. Hintergrund (Papierfarbe) schätzen und Bild normalisieren
     → leichtes Durchscheinen der Vorderseite verschwindet.
  2. „Tinte“ = Pixel deutlich dunkler als das Papier oder absolut sehr dunkel.
  3. Rand (margin_mm) ausblenden.
  4. Zusammenhängende Flächen klassifizieren:
       - Staub/Specks (sehr klein)                 → ignorieren
       - Lochungen (rund, 3,5–9,5 mm, randnah)     → ignorieren
       - Randlinien/Schatten (lang, dünn, am Rand) → ignorieren
       - alles andere                              → Inhalt
  5. Kennzahlen bilden und mit den Schwellwerten des Profils vergleichen.
     Im Zweifel wird die Seite behalten (eine überflüssige leere Seite ist
     harmloser als eine verlorene beschriebene).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import cv2
import numpy as np

ALGO_VERSION = "1.0"
ANALYSIS_DPI = 150

SENSITIVITY = {
    # Je höher die Empfindlichkeit, desto eher gilt eine Seite als *beschrieben*
    # (= weniger Seiten werden entfernt).
    "niedrig": {"ink_ratio": 0.0015, "block_density": 0.035, "text_components": 16},
    "normal": {"ink_ratio": 0.0008, "block_density": 0.020, "text_components": 10},
    "hoch": {"ink_ratio": 0.0004, "block_density": 0.012, "text_components": 5},
}


@dataclass
class BlankParams:
    sensitivity: str = "normal"
    ink_ratio: float | None = None          # Anteil Inhalts-Pixel an der Fläche
    block_density: float | None = None      # max. Dichte in einem 10-mm-Block
    text_components: int | None = None      # Anzahl textähnlicher Flächen
    margin_mm: float = 4.0
    remove_holes: bool = True
    hole_zone_mm: float = 25.0
    hole_min_mm: float = 3.5
    hole_max_mm: float = 9.5
    darkness_delta: int = 70                # Mindestabstand zur Papierhelligkeit (0–255)
    absolute_dark: int = 80                 # absolut dunkle Pixel zählen immer
    speck_mm2: float = 0.15
    ocr_verify: bool = True

    @classmethod
    def from_profile(cls, cfg: dict | None) -> "BlankParams":
        cfg = cfg or {}
        p = cls(**{k: v for k, v in cfg.items() if k in cls.__dataclass_fields__ and v not in (None, "")})
        base = SENSITIVITY.get(p.sensitivity, SENSITIVITY["normal"])
        p.ink_ratio = float(p.ink_ratio if p.ink_ratio is not None else base["ink_ratio"])
        p.block_density = float(p.block_density if p.block_density is not None else base["block_density"])
        p.text_components = int(p.text_components if p.text_components is not None else base["text_components"])
        return p


@dataclass
class BlankResult:
    blank: bool
    uncertain: bool
    reason: str
    metrics: dict = field(default_factory=dict)
    holes: list = field(default_factory=list)
    artifacts: int = 0

    def to_dict(self):
        return asdict(self)


def to_gray(img: np.ndarray) -> np.ndarray:
    if img.ndim == 3:
        return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if img.dtype == bool:
        return np.where(img, 255, 0).astype(np.uint8)
    return img


def _background(g: np.ndarray) -> np.ndarray:
    """Papierhelligkeit schätzen: Closing (Max-Filter) auf 1/4 Auflösung."""
    small = cv2.resize(g, (max(1, g.shape[1] // 4), max(1, g.shape[0] // 4)), interpolation=cv2.INTER_AREA)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))  # ≈ 10 mm bei 150 dpi
    bg = cv2.morphologyEx(small, cv2.MORPH_CLOSE, k)
    bg = cv2.dilate(bg, k)
    bg = cv2.medianBlur(bg, 5)
    return cv2.resize(bg, (g.shape[1], g.shape[0]), interpolation=cv2.INTER_LINEAR)


def analyze(img: np.ndarray, dpi: int, params: BlankParams, want_overlay: bool = True
            ) -> tuple[BlankResult, np.ndarray | None]:
    g = to_gray(img)
    scale = ANALYSIS_DPI / float(dpi)
    if abs(scale - 1) > 0.01:
        g = cv2.resize(g, (max(1, round(g.shape[1] * scale)), max(1, round(g.shape[0] * scale))),
                       interpolation=cv2.INTER_AREA)
    h, w = g.shape
    pxmm = ANALYSIS_DPI / 25.4

    bg = _background(g)
    norm = cv2.divide(g, np.maximum(bg, 1), scale=255)
    ink = ((norm < 255 - params.darkness_delta) | (g < params.absolute_dark)).astype(np.uint8)

    m = int(round(params.margin_mm * pxmm))
    valid = np.zeros_like(ink)
    valid[m:h - m, m:w - m] = 1
    ink &= valid
    area_px = max(1, int(valid.sum()))

    n, labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    keep = np.zeros(n, dtype=np.uint8)
    holes, artifacts, text_like, largest = [], 0, 0, 0.0
    speck_px = params.speck_mm2 * pxmm * pxmm
    zone = params.hole_zone_mm * pxmm

    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if area < speck_px:
            continue
        wmm, hmm = bw / pxmm, bh / pxmm
        touches = x <= m + 1 or y <= m + 1 or x + bw >= w - m - 1 or y + bh >= h - m - 1
        cx, cy = x + bw / 2, y + bh / 2
        edge_dist = min(cx, cy, w - cx, h - cy)

        if params.remove_holes and edge_dist < zone and _is_hole(labels, i, stats[i], wmm, hmm, touches, params):
            holes.append({"x_mm": round(cx / pxmm, 1), "y_mm": round(cy / pxmm, 1),
                          "d_mm": round(max(wmm, hmm), 1)})
            continue
        if touches and max(wmm, hmm) > 25 and min(wmm, hmm) < 2.5:
            artifacts += 1  # Papierkante / Schattenlinie
            continue

        keep[i] = 1
        largest = max(largest, float(area) / (pxmm * pxmm))
        if 1.0 <= hmm <= 12 and wmm <= 60:
            text_like += 1

    content = keep[labels]
    ink_ratio = float(content.sum()) / area_px
    block = int(round(10 * pxmm))
    max_block = 0.0
    if block > 0 and h > 2 * m + block and w > 2 * m + block:
        integral = cv2.integral(content)
        ys = np.arange(m, h - m - block + 1, block // 2)
        xs = np.arange(m, w - m - block + 1, block // 2)
        Y, X = np.meshgrid(ys, xs, indexing="ij")
        sums = integral[Y + block, X + block] - integral[Y, X + block] - integral[Y + block, X] + integral[Y, X]
        max_block = float(sums.max()) / (block * block) if sums.size else 0.0

    metrics = {
        "ink_ratio": round(ink_ratio, 6),
        "block_density": round(max_block, 4),
        "text_components": text_like,
        "largest_component_mm2": round(float(largest), 1),
        "holes": len(holes),
        "edge_artifacts": artifacts,
        "paper_brightness": int(np.median(bg)),
    }
    hits = []
    if ink_ratio >= params.ink_ratio:
        hits.append(f"Tintenanteil {ink_ratio:.4%} ≥ {params.ink_ratio:.4%}")
    if max_block >= params.block_density:
        hits.append(f"Blockdichte {max_block:.3f} ≥ {params.block_density:.3f}")
    if text_like >= params.text_components:
        hits.append(f"{text_like} textähnliche Flächen ≥ {params.text_components}")
    blank = not hits
    # Grenzfall: alle Werte über 50 % ihres Schwellwerts, aber keiner darüber
    closeness = max(ink_ratio / params.ink_ratio, max_block / params.block_density,
                    text_like / max(1, params.text_components))
    uncertain = blank and closeness >= 0.5
    reason = "; ".join(hits) if hits else f"alle Kennzahlen unter Schwellwert (max. {closeness:.0%})"
    result = BlankResult(blank=blank, uncertain=uncertain, reason=reason, metrics=metrics, holes=holes,
                         artifacts=artifacts)

    overlay = None
    if want_overlay:
        overlay = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)
        overlay = cv2.addWeighted(overlay, 0.55, np.full_like(overlay, 255), 0.45, 0)
        overlay[content.astype(bool)] = (0, 0, 230)
        cv2.rectangle(overlay, (m, m), (w - m, h - m), (160, 160, 160), 1)
        for hole in holes:
            c = (int(hole["x_mm"] * pxmm), int(hole["y_mm"] * pxmm))
            cv2.circle(overlay, c, int(hole["d_mm"] * pxmm / 2) + 4, (230, 120, 0), 2)
        label = ("LEER" if blank else "INHALT") + (" (unsicher)" if uncertain else "")
        cv2.putText(overlay, label, (m + 8, m + 30), cv2.FONT_HERSHEY_SIMPLEX, 0.9,
                    (0, 150, 0) if blank else (0, 0, 200), 2, cv2.LINE_AA)
    return result, overlay


def _is_hole(labels, idx, stat, wmm, hmm, touches, p: BlankParams) -> bool:
    x, y, bw, bh, area = stat
    big, small = max(wmm, hmm), min(wmm, hmm)
    if not (p.hole_min_mm <= big <= p.hole_max_mm):
        return False
    # Am Rand angeschnittene Löcher dürfen „halbrund“ sein
    if not touches and small < 0.6 * big:
        return False
    if touches and small < 0.35 * big:
        return False
    comp = (labels[y:y + bh, x:x + bw] == idx).astype(np.uint8)
    contours, _ = cv2.findContours(comp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return False
    cnt = max(contours, key=cv2.contourArea)
    filled = cv2.contourArea(cnt)
    (_, _), r = cv2.minEnclosingCircle(cnt)
    circ_area = np.pi * r * r
    if circ_area <= 0:
        return False
    roundness = filled / circ_area
    # volle Kreise ≈ 0,8–1,0; Ringe (nur Schattenkontur) haben trotzdem eine runde Außenkontur
    return roundness >= (0.4 if touches else 0.6)


def ocr_has_text(img: np.ndarray, dpi: int, lang: str = "deu+eng", min_words: int = 3) -> tuple[bool, int]:
    """Letzte Rettung für Grenzfälle: findet Tesseract echte Wörter, wird die Seite behalten."""
    try:
        import pytesseract
    except ImportError:
        return False, 0
    g = to_gray(img)
    if dpi > 300:
        f = 300 / dpi
        g = cv2.resize(g, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
    try:
        data = pytesseract.image_to_data(g, lang=lang, output_type=pytesseract.Output.DICT, config="--psm 11")
    except Exception:  # noqa: BLE001
        return False, 0
    words = 0
    for text, conf in zip(data["text"], data["conf"]):
        t = (text or "").strip()
        try:
            c = float(conf)
        except (TypeError, ValueError):
            c = -1
        if c >= 60 and sum(ch.isalnum() for ch in t) >= 3:
            words += 1
    return words >= min_words, words

"""Schräglagen-Erkennung und -Korrektur vor der OCR.

Verfahren (Projektionsprofil nach Postl, abgesichert):
  1. Arbeitskopie mit 150 dpi, Hintergrund ausgleichen, Tintenpixel bestimmen.
  2. Ränder (Einzugsschatten, Lochung, Scannerkante) und große Flächen
     (Fotos, Logos, schwarze Balken) verwerfen – sie würden das Profil verfälschen.
  3. Für jeden Kandidatenwinkel die Tintenpixel drehen und das Zeilen- und das
     Spaltenprofil bilden. Gerade Textzeilen ergeben scharfe Spitzen, die Summe der
     quadrierten Nachbardifferenzen ist dann maximal. Grobsuche ±20° in 0,5°,
     Feinsuche ±0,6° in 0,05°, danach parabolische Interpolation.
     Das Spaltenprofil erkennt auch quer liegende Seiten (Text um 90° gedreht);
     die 90°-Drehung selbst erledigt ocrmypdf verlustfrei über /Rotate.
  4. Plausibilität: deutliche Spitze gegenüber dem Median aller Winkel, genug Tinte,
     und obere/untere (bzw. linke/rechte) Hälfte müssen unabhängig denselben Winkel
     liefern. Erst dann wird gedreht – im Zweifel bleibt die Seite unverändert.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, asdict

import cv2
import numpy as np

log = logging.getLogger(__name__)

WORK_DPI = 150
MAX_ANGLE = 20.0
MIN_ANGLE = 0.08       # darunter nicht drehen (Interpolation kostet mehr Schärfe als sie bringt)
MIN_POINTS = 1500
MIN_RATIO = 1.6        # Spitze / Median der Grobsuche
MAX_HALF_DIFF = 0.5    # Grad, erlaubte Abweichung zwischen den beiden Seitenhälften


@dataclass
class Skew:
    angle: float = 0.0          # Drehung (Grad, gegen den Uhrzeigersinn) zur Korrektur
    confident: bool = False
    axis: str = "rows"          # rows = Zeilen waagerecht, cols = Seite liegt quer
    ratio: float = 0.0
    points: int = 0
    reason: str = ""

    def dict(self):
        return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in asdict(self).items()}


def _gray(img: np.ndarray) -> np.ndarray:
    return img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def ink_points(img: np.ndarray, dpi: int) -> np.ndarray:
    """Koordinaten (x, y) der Texttinte in der 150-dpi-Arbeitskopie."""
    g = _gray(img)
    f = min(1.0, WORK_DPI / float(dpi or 300))
    small = cv2.resize(g, None, fx=f, fy=f, interpolation=cv2.INTER_AREA) if f < 1 else g.copy()
    h, w = small.shape
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
    bg = cv2.medianBlur(cv2.morphologyEx(small, cv2.MORPH_CLOSE, k), 5)
    norm = cv2.divide(small, np.maximum(bg, 1), scale=255)
    ink = (norm < 165).astype(np.uint8)
    # Ränder ausblenden: 6 % seitlich, 4 % oben/unten
    mx, my = int(w * 0.06), int(h * 0.04)
    ink[:my] = 0; ink[h - my:] = 0; ink[:, :mx] = 0; ink[:, w - mx:] = 0
    n, lab, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    mm = WORK_DPI / 25.4
    cw, ch, area = stats[:, cv2.CC_STAT_WIDTH], stats[:, cv2.CC_STAT_HEIGHT], stats[:, cv2.CC_STAT_AREA]
    # Behalten: Zeichen und Linien; verwerfen: Staub, Flächen (Fotos/Balken)
    keep = (area >= 4) & (np.minimum(cw, ch) <= 12 * mm) & (area <= (25 * mm) ** 2)
    keep[0] = False
    mask = keep[lab]
    ys, xs = np.nonzero(mask)
    if len(xs) > 400_000:   # sehr volle Seiten ausdünnen
        sel = np.random.default_rng(0).choice(len(xs), 400_000, replace=False)
        xs, ys = xs[sel], ys[sel]
    return np.stack([xs - w / 2.0, ys - h / 2.0], axis=1).astype(np.float32)


def _score(pts: np.ndarray, angle: float, axis: str) -> float:
    a = np.deg2rad(angle)
    c, s = np.cos(a), np.sin(a)
    # Gleiche Konvention wie cv2.getRotationMatrix2D(center, angle, 1)
    v = (-s * pts[:, 0] + c * pts[:, 1]) if axis == "rows" else (c * pts[:, 0] + s * pts[:, 1])
    v = np.rint(v - v.min()).astype(np.int64)
    hist = np.bincount(v).astype(np.float64)
    d = np.diff(hist)
    return float(np.dot(d, d))


def _search(pts: np.ndarray, axis: str):
    coarse = np.arange(-MAX_ANGLE, MAX_ANGLE + 1e-6, 0.5)
    sc = np.array([_score(pts, a, axis) for a in coarse])
    i = int(sc.argmax())
    ratio = sc[i] / max(np.median(sc), 1e-9)
    fine = np.arange(coarse[i] - 0.6, coarse[i] + 0.6 + 1e-6, 0.05)
    fs = np.array([_score(pts, a, axis) for a in fine])
    j = int(fs.argmax())
    best = fine[j]
    if 0 < j < len(fs) - 1:   # Parabel durch die drei besten Punkte
        y0, y1, y2 = fs[j - 1], fs[j], fs[j + 1]
        den = y0 - 2 * y1 + y2
        if den < 0:
            best += 0.05 * 0.5 * (y0 - y2) / den
    return float(best), float(ratio)


def estimate(img: np.ndarray, dpi: int) -> Skew:
    pts = ink_points(img, dpi)
    if len(pts) < MIN_POINTS:
        return Skew(points=len(pts), reason="zu wenig Text")
    results = {axis: _search(pts, axis) for axis in ("rows", "cols")}
    axis = max(results, key=lambda a: results[a][1])
    angle, ratio = results[axis]
    sk = Skew(angle=angle, axis=axis, ratio=ratio, points=len(pts))
    if ratio < MIN_RATIO:
        sk.reason = "kein eindeutiges Zeilenmuster"
        return sk
    # Gegenprobe: beide Hälften quer zur Zeilenrichtung getrennt auswerten
    split = pts[:, 1] if axis == "rows" else pts[:, 0]
    halves = [pts[split < 0], pts[split >= 0]]
    if all(len(h) >= MIN_POINTS // 2 for h in halves):
        a1, r1 = _search(halves[0], axis)
        a2, r2 = _search(halves[1], axis)
        strong = [a for a, r in ((a1, r1), (a2, r2)) if r >= MIN_RATIO]
        if len(strong) == 2 and abs(a1 - a2) > MAX_HALF_DIFF:
            sk.reason = f"Hälften uneinig ({a1:.2f}° / {a2:.2f}°)"
            return sk
        if strong and min(abs(a - angle) for a in strong) > MAX_HALF_DIFF:
            sk.reason = "Gegenprobe abweichend"
            return sk
    sk.confident = True
    sk.reason = "ok"
    return sk


def paper_color(img: np.ndarray):
    """Papierfarbe für die frei werdenden Ecken (heller Anteil der Seite)."""
    if img.ndim == 2:
        return int(np.percentile(img[::8, ::8], 90))
    sample = img[::8, ::8].reshape(-1, img.shape[2])
    lum = sample.mean(axis=1)
    bright = sample[lum >= np.percentile(lum, 80)]
    return tuple(int(v) for v in np.median(bright, axis=0))


def rotate(img: np.ndarray, angle: float) -> np.ndarray:
    """Um die Bildmitte drehen, gleiche Größe (Papierformat bleibt erhalten)."""
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle, 1.0)
    bilevel = img.ndim == 2 and len(np.unique(img[::17, ::17])) <= 2
    out = cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_LINEAR if bilevel else cv2.INTER_CUBIC,
                         borderMode=cv2.BORDER_CONSTANT, borderValue=paper_color(img))
    if bilevel:
        out = np.where(out >= 128, 255, 0).astype(np.uint8)
    return out


class SheetDeskewer:
    """Pro Job: merkt sich die Vorderseiten-Winkel, damit fast leere Rückseiten
    (nur Stempel, Unterschrift) den Winkel ihrer Vorderseite übernehmen können.
    Die Rückseite ist gespiegelt aufgenommen, ihr Winkel hat daher meist das
    umgekehrte Vorzeichen – das Verhältnis wird aus sicheren Seitenpaaren gelernt."""

    def __init__(self):
        self.front: dict = {}
        self.signs: list[int] = []

    def process(self, img: np.ndarray, dpi: int, page: dict):
        sk = estimate(img, dpi)
        sheet, side = page.get("sheet"), page.get("side")
        if side == "front":
            self.front[sheet] = sk
        elif side == "back" and sheet in self.front:
            fr = self.front[sheet]
            if sk.confident and fr.confident and abs(fr.angle) >= 0.3 and abs(sk.angle) >= 0.3:
                self.signs.append(1 if (sk.angle > 0) == (fr.angle > 0) else -1)
            elif not sk.confident and fr.confident:
                sign = 1 if sum(self.signs) > 0 else -1
                sk = Skew(angle=sign * fr.angle, confident=True, axis=fr.axis, ratio=fr.ratio,
                          points=sk.points, reason="von Vorderseite übernommen")
        if sk.confident and abs(sk.angle) >= MIN_ANGLE:
            img = rotate(img, sk.angle)
        return img, sk

"""Lochungen erkennen und entfernen.

Abheftlöcher sind 5–6 mm groß (Norm-Locher 5,5 mm) und sitzen 7–15 mm vom Blattrand –
links, bei Rückseiten rechts, bei quer gelochten Blättern oben/unten. Vorkommen:
2-fach (80 mm Abstand), 4-fach (z. B. 21/80/21 mm), und „doppelt“, wenn ein zweites Mal
knapp daneben gelocht wurde – dann verschmelzen zwei Kreise zu einem länglichen Fleck.

Erkennung je Fleck, dessen Mitte 3–18 mm vom nächsten Blattrand liegt:
  1. Maske „dunkler als Papier“, Innenflächen gefüllt (Löcher erscheinen je nach
     Scannerhintergrund als Scheibe oder nur als Schattenring).
  2. Größter Innenkreis (Distanztransformation): Radius 2–4,5 mm.
  3. Der Fleck muss sich durch Kreise dieses Radius vollständig erklären lassen:
     Kreise um alle Mittelachsen-Punkte nachzeichnen und mit dem Fleck vergleichen
     (Überdeckung ≥ 85 %). Ein Loch, zwei oder drei überlappende Löcher passen, ein
     gefülltes Quadrat, ein Balken, ein Logo oder Text nicht.
Entfernt wird per Inpainting – überdeckt ein Loch eine Linie, wird sie weitergeführt.
"""
from __future__ import annotations

import logging

import cv2
import numpy as np

log = logging.getLogger(__name__)

EDGE_MIN_MM, EDGE_MAX_MM = 3.0, 18.0   # Lage der Lochmitte vom nächsten Blattrand
R_MIN_MM, R_MAX_MM = 2.0, 4.6


def _paper_level(g: np.ndarray) -> float:
    s = g[::6, ::6]
    return float(np.median(s[s >= np.percentile(s, 60)]))


def find_holes(img: np.ndarray, dpi: int) -> list[dict]:
    """→ Liste erkannter Lochungen: {x, y, w, h, circles, mask(bool, Bildgröße-Ausschnitt)}."""
    g = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h, w = g.shape
    mm = dpi / 25.4
    paper = _paper_level(g)
    mask = (g < paper - 35).astype(np.uint8)
    # Ringe schließen und füllen
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (max(3, int(0.6 * mm)) | 1,) * 2)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, k)
    # Innenflächen füllen (Ringe → Scheiben)
    cnts, hier = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hier is not None:
        for i, c in enumerate(cnts):
            if hier[0][i][3] == -1:
                cv2.drawContours(mask, [c], -1, 1, thickness=cv2.FILLED)
    # Dünne Strukturen (Linien, Schrift) entfernen – Lochflächen bleiben; so trennt sich ein Loch
    # auch von einer Linie oder einem Rahmen, der durch das Loch läuft
    ko = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(2.2 * mm) | 1,) * 2)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, ko)
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    found = []
    rmin, rmax = R_MIN_MM * mm, R_MAX_MM * mm
    for cnt in contours:
        x, y, bw, bh = cv2.boundingRect(cnt)
        cx, cy = x + bw / 2, y + bh / 2
        if not (EDGE_MIN_MM * mm <= min(cx, cy, w - cx, h - cy) <= EDGE_MAX_MM * mm):
            continue
        if max(bw, bh) < 2 * rmin * 0.9 or max(bw, bh) > 2 * rmax * 3.2 or min(bw, bh) > 2 * rmax * 1.35:
            continue
        pad = int(rmax) + 2
        x0, y0 = max(0, x - pad), max(0, y - pad)
        x1, y1 = min(w, x + bw + pad), min(h, y + bh + pad)
        comp = np.zeros((y1 - y0, x1 - x0), np.uint8)
        cv2.drawContours(comp, [cnt - [x0, y0]], -1, 1, thickness=cv2.FILLED)
        # Am Bildrand angeschnittene Löcher: Bildrand nicht als Hintergrund werten
        at_border = x0 == 0 or y0 == 0 or x1 == w or y1 == h
        dt_src = cv2.copyMakeBorder(comp, pad, pad, pad, pad, cv2.BORDER_REPLICATE) if at_border else comp
        dt = cv2.distanceTransform(dt_src, cv2.DIST_L2, 5)
        if at_border:
            dt = dt[pad:-pad, pad:-pad]
        r = float(dt.max())
        if not (rmin <= r <= rmax):
            continue
        # Fleck durch Kreise vom Radius r nachzeichnen
        centers = (dt >= 0.82 * r).astype(np.uint8)
        recon = np.zeros_like(comp)
        step = max(1, int(r / 4))
        ys, xs = np.nonzero(centers)
        for yy, xx in zip(ys, xs):
            if yy % step == 0 and xx % step == 0 or len(ys) < 50:
                cv2.circle(recon, (int(xx), int(yy)), int(round(dt[yy, xx])), 1, -1)
        inter = np.logical_and(recon, comp).sum()
        union = np.logical_or(recon, comp).sum()
        if union == 0 or inter / union < 0.85:
            continue
        n, _ = cv2.connectedComponents(centers)
        n_circ = max(1, int(round(comp.sum() / (np.pi * r * r))))
        if n_circ > 4:
            continue
        edge_mm = min(cx, cy, w - cx, h - cy) / mm
        found.append({"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0, "mask": comp.astype(bool),
                      "radius_mm": round(r / mm, 2), "circles": n_circ, "edge_mm": round(edge_mm, 1)})
    return found


def _continue_lines(src: np.ndarray, out: np.ndarray, full: np.ndarray, dpi: int) -> None:
    """Waagerechte/senkrechte Linien (Tabellenrahmen, Falzmarken), die auf beiden Seiten eines
    entfernten Lochs ankommen, quer durch die Lochfläche weiterführen."""
    g = src if src.ndim == 2 else cv2.cvtColor(src, cv2.COLOR_BGR2GRAY)
    paper = _paper_level(g)
    probe = max(2, int(0.8 * dpi / 25.4))
    n, lab, st, _ = cv2.connectedComponentsWithStats(full)
    for i in range(1, n):
        x, y, w, h = st[i][:4]
        reg = lab[y:y + h, x:x + w] == i
        for horizontal in (True, False):
            for k in range(h if horizontal else w):
                line = reg[k] if horizontal else reg[:, k]
                idx = np.nonzero(line)[0]
                if idx.size == 0:
                    continue
                a, b = idx[0], idx[-1]
                if horizontal:
                    yy = y + k
                    l = g[yy, max(0, x + a - probe): x + a]
                    r = g[yy, x + b + 1: x + b + 1 + probe]
                else:
                    xx = x + k
                    l = g[max(0, y + a - probe): y + a, xx]
                    r = g[y + b + 1: y + b + 1 + probe, xx]
                if l.size and r.size and l.max() < paper - 60 and r.max() < paper - 60:
                    if horizontal:
                        val = (src[yy, x + a - 1].astype(np.int32) + src[yy, min(src.shape[1] - 1, x + b + 1)]) // 2
                        out[yy, x + a: x + b + 1] = val
                    else:
                        val = (src[y + a - 1, xx].astype(np.int32) + src[min(src.shape[0] - 1, y + b + 1), xx]) // 2
                        out[y + a: y + b + 1, xx] = val


def remove_holes(img: np.ndarray, dpi: int) -> tuple[np.ndarray, list[dict]]:
    holes = find_holes(img, dpi)
    if not holes:
        return img, []
    mm = dpi / 25.4
    full = np.zeros(img.shape[:2], np.uint8)
    for hl in holes:
        y, x = hl["y"], hl["x"]
        full[y:y + hl["h"], x:x + hl["w"]] |= hl["mask"].astype(np.uint8)
    grow = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (max(3, int(1.2 * mm)) | 1,) * 2)
    full = cv2.dilate(full, grow)   # Schattenkante mitnehmen
    out = cv2.inpaint(img, full * 255, max(3, int(1.5 * mm)), cv2.INPAINT_TELEA)
    _continue_lines(img, out, full, dpi)
    if out.ndim == 2 and len(np.unique(img[::17, ::17])) <= 2:
        out = np.where(out >= 128, 255, 0).astype(np.uint8)
    for hl in holes:
        hl.pop("mask", None)
    return out, holes

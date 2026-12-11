"""Lochungen erkennen und entfernen.

Abheftlöcher sind 5–6 mm groß (Norm-Locher 5,5 mm) und sitzen 7–15 mm vom Blattrand –
links, bei Rückseiten rechts, bei quer gelochten Blättern oben/unten. Vorkommen:
2-fach (80 mm Abstand), 4-fach (z. B. 21/80/21 mm), und „doppelt“, wenn ein zweites Mal
knapp daneben gelocht wurde – dann verschmelzen zwei Kreise zu einem länglichen Fleck.

Erkennung je Fleck, dessen Mitte 6–18 mm vom nächsten Blattrand liegt:
  1. Maske „dunkler als Papier“, Innenflächen gefüllt (Löcher erscheinen je nach
     Scannerhintergrund als Scheibe oder nur als Schattenring).
  2. Größter Innenkreis (Distanztransformation): Radius 2–4,5 mm.
  3. Der Fleck muss sich durch Kreise dieses Radius vollständig erklären lassen:
     Kreise um alle Mittelachsen-Punkte nachzeichnen und mit dem Fleck vergleichen
     (Überdeckung ≥ 85 %). Ein Loch, zwei oder drei überlappende Löcher passen, ein
     gefülltes Quadrat, ein Balken, ein Logo oder Text nicht.
Zusätzliche Sicherungen gegen Fehltreffer: Lochfarbe grau (nicht farbig), frei stehend (keine
dicken Formen im Umfeld), oben/unten nur paarweise im Lochabstand. Grenze: Ein fetter, runder
Buchstabe oder Punkt mitten in der Lochzone (Mitte 6–18 mm vom linken/rechten Rand) kann weiterhin
als Loch gelten – dort steht bei abgehefteten Dokumenten üblicherweise nichts.
Entfernt wird mit der umgebenden Papierfarbe – überdeckt ein Loch eine Linie, wird sie weitergeführt.
"""
from __future__ import annotations

import logging

import cv2
import numpy as np

log = logging.getLogger(__name__)

EDGE_MIN_MM, EDGE_MAX_MM = 6.0, 18.0   # Lage der Lochmitte vom nächsten Blattrand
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
    raw = (g < paper - 35).astype(np.uint8)
    ko = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(2.2 * mm) | 1,) * 2)
    # Durchgang 1: ohne Lückenschließen. Schrift und Linien bleiben dünn und verschwinden beim
    # Öffnen vollständig – übrig bleiben nur flächige Löcher, auch wenn sie Schrift berühren.
    m1 = cv2.morphologyEx(raw, cv2.MORPH_OPEN, ko)
    # Durchgang 2: Lücken schließen und Innenflächen füllen, damit Löcher, die nur als
    # Schattenring erscheinen (weißer Scannerhintergrund), zur Scheibe werden.
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (max(3, int(0.6 * mm)) | 1,) * 2)
    m2 = cv2.morphologyEx(raw, cv2.MORPH_CLOSE, k)
    cnts, hier = cv2.findContours(m2, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hier is not None:
        for i, c in enumerate(cnts):
            if hier[0][i][3] == -1:
                cv2.drawContours(m2, [c], -1, 1, thickness=cv2.FILLED)
    m2 = cv2.morphologyEx(m2, cv2.MORPH_OPEN, ko)
    found = []
    for mask in (m1, m2):
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        for cnt in contours:
            x, y, bw, bh = cv2.boundingRect(cnt)
            cx, cy = x + bw // 2, y + bh // 2
            if any(0 <= cy - f["y"] < f["h"] and 0 <= cx - f["x"] < f["w"] and f["mask"][cy - f["y"], cx - f["x"]] for f in found):
                continue   # schon im ersten Durchgang gefunden
            hit = _check_blob(cnt, g, mm, img)
            if hit:
                found.append(hit)
    return _plausible_layout(found, w, h, mm)


def _plausible_layout(found: list[dict], w: int, h: int, mm: float) -> list[dict]:
    """Links/rechts (übliche Heftkante, Rückseiten rechts) genügt ein einzelnes Loch. Oben/unten
    (quer gelochte Blätter) nur, wenn ein zweites Loch an derselben Kante im typischen Abstand
    liegt (2-fach 80 mm, 4-fach 21–80 mm) – ein einzelner runder Fleck oben ist meist ein Logo."""
    def edge(f):
        cx, cy = f["x"] + f["w"] / 2, f["y"] + f["h"] / 2
        d = {"left": cx, "right": w - cx, "top": cy, "bottom": h - cy}
        return min(d, key=d.get), cx, cy
    info = [(f, *edge(f)) for f in found]
    keep = []
    for f, e, cx, cy in info:
        if e in ("left", "right"):
            keep.append(f)
            continue
        partners = [cx2 for f2, e2, cx2, _ in info if f2 is not f and e2 == e and 18 * mm <= abs(cx2 - cx) <= 130 * mm]
        if partners:
            keep.append(f)
        else:
            log.debug("Einzelner Kandidat am %s Rand verworfen (vermutlich Logo/Bild)", "oberen" if e == "top" else "unteren")
    return keep


def _check_blob(cnt, g: np.ndarray, mm: float, img: np.ndarray) -> dict | None:
    h, w = g.shape
    rmin, rmax = R_MIN_MM * mm, R_MAX_MM * mm
    x, y, bw, bh = cv2.boundingRect(cnt)
    cx, cy = x + bw / 2, y + bh / 2
    if not (EDGE_MIN_MM * mm <= min(cx, cy, w - cx, h - cy) <= EDGE_MAX_MM * mm):
        return None
    if max(bw, bh) < 2 * rmin * 0.9 or max(bw, bh) > 2 * rmax * 3.2 or min(bw, bh) > 2 * rmax * 1.35:
        return None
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
    log.debug('Kandidat x=%d y=%d %dx%d r=%.2fmm', x, y, bw, bh, r / mm)
    if not (rmin <= r <= rmax):
        return None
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
    removal = comp
    if union == 0 or inter / union < 0.85:
        # Loch berührt Schrift (z. B. senkrecht gedruckte Firmenangaben am Rand): Die Kreise
        # liegen vollständig im Fleck, der Rest ist Schrift. Unterscheidbar am Tonwert –
        # ein Loch ist gleichmäßig (Scannerhintergrund), Schrift ist Tinte auf Papier.
        gsub = g[y0:y1, x0:x1]
        log.debug('  IoU %.2f, Präzision %.2f, Abdeckung %.2f', inter / max(union, 1), inter / max(1, recon.sum()), inter / max(1, comp.sum()))
        if not _hole_with_text(gsub, comp, recon, inter, mm):
            return None
        removal = recon   # nur das Loch entfernen, die Schrift bleibt
    # Ein Loch steht frei: im Ring um das Loch höchstens dünne Schrift, keine dicken Formen
    # (Nachbarbuchstaben eines fetten Logos, Balken, Bildkanten)
    gsub = g[y0:y1, x0:x1]
    k_in = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (max(3, int(1.6 * mm)) | 1,) * 2)
    k_out = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (max(5, int(6 * mm)) | 1,) * 2)
    rec_u8 = recon.astype(np.uint8)
    ann = (cv2.dilate(rec_u8, k_out) & ~cv2.dilate(rec_u8, k_in)).astype(bool)
    ann &= ~removal.astype(bool) if removal is not comp else ~comp.astype(bool)
    dark_ann = ((gsub < _paper_level(g) - 35) & ann).astype(np.uint8)
    k_thick = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (max(3, int(1.2 * mm)) | 1,) * 2)
    thick_ann = cv2.morphologyEx(dark_ann, cv2.MORPH_OPEN, k_thick).sum() / max(1, int(ann.sum()))
    log.debug("  dicke Formen im Umfeld: %.2f", thick_ann)
    if thick_ann > 0.12:
        return None
    if img.ndim == 3:
        # Löcher zeigen den grauen Scannerhintergrund – farbige Flecken (Logos, Stempel) sind keine
        sub = img[y0:y1, x0:x1].astype(np.int16)
        sat = (sub.max(axis=2) - sub.min(axis=2))[recon.astype(bool)]
        if sat.size and float(np.median(sat)) > 35:
            return None
    n_circ = max(1, int(round(removal.sum() / (np.pi * r * r))))
    if n_circ > 4:
        return None
    edge_mm = min(cx, cy, w - cx, h - cy) / mm
    return {"x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0, "mask": removal.astype(bool),
            "radius_mm": round(r / mm, 2), "circles": n_circ, "edge_mm": round(edge_mm, 1)}


def _hole_with_text(g: np.ndarray, comp: np.ndarray, recon: np.ndarray, inter: int, mm: float) -> bool:
    """Fleck = Loch(er) + angrenzende Schrift?  Kreise liegen im Fleck, decken ihn großteils ab,
    das Lochinnere ist gleichmäßig und der Rest sieht anders aus (Tinte/Papier-Gemisch)."""
    rec = int(recon.sum())
    if rec == 0 or inter / rec < 0.9 or inter / max(1, int(comp.sum())) < 0.5:
        return False
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (max(3, int(0.8 * mm)) | 1,) * 2)
    core = cv2.erode(recon, k).astype(bool)
    rest = np.logical_and(comp.astype(bool), ~cv2.dilate(recon, k).astype(bool))
    if core.sum() < 20 or rest.sum() < 10:
        return False
    inside, outside = g[core].astype(np.float32), g[rest].astype(np.float32)
    log.debug("  Loch: Median %.0f Streuung %.1f | Rest: Median %.0f Streuung %.1f (%d px)",
              np.median(inside), inside.std(), np.median(outside), outside.std(), outside.size)
    # Der Rest muss aus dünnen Strichen bestehen (kleine Schrift). Dicke Balken – etwa der Rest
    # eines Logobuchstabens, in dessen Rundung ein Lochkreis passt – sprechen gegen ein Loch.
    ko = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (max(3, int(1.2 * mm)) | 1,) * 2)
    thick = cv2.morphologyEx((rest & (g < np.percentile(g, 98) - 35)).astype(np.uint8), cv2.MORPH_OPEN, ko).sum()
    log.debug("  dicker Anteil im Rest: %.2f", thick / max(1, rest.sum()))
    if thick > 0.2 * rest.sum():
        return False
    tone_ok = inside.std() <= 28 and (abs(float(np.median(outside)) - float(np.median(inside))) > 25
                                      or outside.std() > 1.5 * inside.std() + 12)
    # Schrift hängt einseitig am Loch; bei einem Quadrat o. ä. liegen die Überstände ringsum
    ys, xs = np.nonzero(recon)
    cy, cx = ys.mean(), xs.mean()
    ry, rx = np.nonzero(rest)
    ang = np.arctan2(ry - cy, rx - cx)
    best = max(float(np.mean(np.cos(ang - a) > 0)) for a in np.linspace(-np.pi, np.pi, 16, endpoint=False))
    log.debug("  einseitig: %.2f, Tonwert passt: %s", best, tone_ok)
    return tone_ok or best >= 0.85


def _continue_lines(src: np.ndarray, out: np.ndarray, full: np.ndarray, dpi: int) -> None:
    """Waagerechte/senkrechte Linien (Tabellenrahmen, Falzlinien), die auf beiden Seiten eines
    entfernten Lochs ankommen, quer durch die Lochfläche weiterführen.

    Als Linie gilt nur, was auf beiden Seiten mindestens 4 mm durchgehend dunkel und höchstens
    1,5 mm dick ist – Schrift neben dem Loch wird so nicht zu Strichen verlängert."""
    g = src if src.ndim == 2 else cv2.cvtColor(src, cv2.COLOR_BGR2GRAY)
    mm = dpi / 25.4
    dark = g < _paper_level(g) - 60
    L, max_thick = max(3, int(4 * mm)), max(2, int(1.5 * mm))
    n, lab, st, _ = cv2.connectedComponentsWithStats(full)
    H, W = g.shape
    for i in range(1, n):
        x, y, w, h = st[i][:4]
        reg = lab[y:y + h, x:x + w] == i
        for horizontal in (True, False):
            hits = []
            for k in range(h if horizontal else w):
                line = reg[k] if horizontal else reg[:, k]
                idx = np.nonzero(line)[0]
                if idx.size == 0:
                    continue
                a0, b0 = idx[0], idx[-1]
                if horizontal:
                    yy = y + k
                    l, r = dark[yy, max(0, x + a0 - L): x + a0], dark[yy, x + b0 + 1: min(W, x + b0 + 1 + L)]
                else:
                    xx = x + k
                    l, r = dark[max(0, y + a0 - L): y + a0, xx], dark[y + b0 + 1: min(H, y + b0 + 1 + L), xx]
                if l.size >= L * 0.8 and r.size >= L * 0.8 and l.mean() >= 0.9 and r.mean() >= 0.9:
                    hits.append((k, a0, b0))
            # nur dünne Bündel zusammenhängender Treffer = Linie
            groups, cur = [], []
            for hit in hits:
                if cur and hit[0] != cur[-1][0] + 1:
                    groups.append(cur); cur = []
                cur.append(hit)
            if cur:
                groups.append(cur)
            for grp in groups:
                if len(grp) > max_thick:
                    continue
                for k, a0, b0 in grp:
                    if horizontal:
                        yy = y + k
                        val = (src[yy, x + a0 - 1].astype(np.int32) + src[yy, min(W - 1, x + b0 + 1)]) // 2
                        out[yy, x + a0: x + b0 + 1] = val
                    else:
                        xx = x + k
                        val = (src[y + a0 - 1, xx].astype(np.int32) + src[min(H - 1, y + b0 + 1), xx]) // 2
                        out[y + a0: y + b0 + 1, xx] = val


def remove_holes(img: np.ndarray, dpi: int) -> tuple[np.ndarray, list[dict]]:
    holes = find_holes(img, dpi)
    if not holes:
        return img, []
    mm = dpi / 25.4
    full = np.zeros(img.shape[:2], np.uint8)
    for hl in holes:
        y, x = hl["y"], hl["x"]
        full[y:y + hl["h"], x:x + hl["w"]] |= hl["mask"].astype(np.uint8)
    grow = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (max(3, int(0.9 * mm)) | 1,) * 2)
    full = cv2.dilate(full, grow)   # Schattenkante mitnehmen
    # Mit Papierfarbe füllen (gemessen im Ring direkt um die Lochung) – kein Verwischen
    # benachbarter Schrift wie beim Inpainting
    ring = cv2.dilate(full, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (max(5, int(2.5 * mm)) | 1,) * 2)).astype(bool) & ~full.astype(bool)
    g = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    paper = _paper_level(g)
    sample = ring & (g >= paper - 30)
    if img.ndim == 3:
        fill = np.median(img[sample], axis=0) if sample.sum() > 20 else np.array([paper] * 3)
    else:
        fill = np.median(img[sample]) if sample.sum() > 20 else paper
    out = img.copy()
    out[full.astype(bool)] = np.asarray(fill, dtype=img.dtype)
    _continue_lines(img, out, full, dpi)
    if out.ndim == 2 and len(np.unique(img[::17, ::17])) <= 2:
        out = np.where(out >= 128, 255, 0).astype(np.uint8)
    for hl in holes:
        hl.pop("mask", None)
    return out, holes

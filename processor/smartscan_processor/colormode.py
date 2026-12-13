"""Automatischer Farbmodus: je Seite entscheiden, ob Farbe, Graustufen oder Schwarzweiß reicht.

Gescannt wird in Farbe; nach Weißabgleich und Aufhellen des Hintergrunds wird jede Seite
bei ~100 dpi untersucht:

* **Farbe**, wenn zusammenhängende farbige Flächen von nennenswerter Größe vorkommen
  (Logo, Stempel, Textmarker, Foto, Unterschrift in blauer Tinte). Farbsäume an schwarzer
  Schrift (Zeilensensor-Versatz) zählen nicht: Farbe direkt neben neutral dunklen Pixeln
  wird ignoriert, Reste entfernt ein kleines Öffnen der Maske.
* **Graustufen**, wenn größere Flächen mit Mitteltönen vorkommen (Schwarzweiß-Foto,
  graue Hinterlegung, Bleistift). Schrift selbst besteht nur aus dünnen Strichen, die das
  Öffnen der Maske entfernt.
* sonst **Schwarzweiß** – reiner Text/Strichgrafik, wird binarisiert und als JBIG2
  sehr klein gespeichert.
"""
from __future__ import annotations

import cv2
import numpy as np

ANALYSIS_DPI = 100
CHROMA_MIN = 18          # Buntheit (LAB a/b-Abstand) ab der ein Pixel als farbig zählt
COLOR_MIN_MM2 = 30       # farbige Fläche ab der die Seite farbig bleibt (≈ kurze Unterschrift in Tinte)
MID_LOW, MID_HIGH = 60, 228   # Mitteltöne (Graustufen 0…255) – heller als Schrift, dunkler als Papier
GRAY_MIN_MM2 = 300       # Mittelton-Fläche ab der Graustufen nötig sind (≈ 2 × 1,5 cm)

LABEL = {"color": "Farbe", "gray": "Graustufen", "bw": "S/W"}


def classify(img: np.ndarray, dpi: int, allow_gray: bool = True) -> tuple[str, dict]:
    """→ ("color" | "gray" | "bw", Messwerte)."""
    dpi = max(int(dpi or 300), 50)
    s = min(1.0, ANALYSIS_DPI / dpi)
    small = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s < 1 else img
    px_mm2 = (25.4 / (dpi * s)) ** 2
    metrics: dict = {}
    if small.ndim == 3:
        lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB)
        L = lab[..., 0]
        # Farbsäume am Zeilensensor sind komplementär (links bläulich, rechts gelblich) – ein leichtes
        # Weichzeichnen der Farbkanäle hebt sie auf, echte Farbflächen bleiben bunt
        a = cv2.GaussianBlur(lab[..., 1].astype(np.float32) - 128, (5, 5), 0)
        b = cv2.GaussianBlur(lab[..., 2].astype(np.float32) - 128, (5, 5), 0)
        chroma = np.sqrt(a * a + b * b)
        colored = ((chroma > CHROMA_MIN) & (L > 25) & (L < 250)).astype(np.uint8)
        # Farbsäume sitzen direkt an schwarzer/grauer Schrift: Umgebung neutraler dunkler Pixel ausnehmen
        neutral_dark = ((L < 160) & (chroma <= CHROMA_MIN)).astype(np.uint8)
        colored[cv2.dilate(neutral_dark, np.ones((5, 5), np.uint8)) > 0] = 0
        colored = cv2.morphologyEx(colored, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
        color_mm2 = float(colored.sum()) * px_mm2
        metrics["color_mm2"] = round(color_mm2, 1)
        if color_mm2 >= COLOR_MIN_MM2:
            return "color", metrics
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    else:
        gray = small
    if not allow_gray:
        return "bw", metrics
    mid = ((gray >= MID_LOW) & (gray <= MID_HIGH)).astype(np.uint8)
    mid = cv2.morphologyEx(mid, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    gray_mm2 = float(mid.sum()) * px_mm2
    metrics["gray_mm2"] = round(gray_mm2, 1)
    return ("gray" if gray_mm2 >= GRAY_MIN_MM2 else "bw"), metrics


def summary(modes: list[str]) -> str:
    """„S. 1 Farbe, S. 2–4 S/W“ – aufeinanderfolgende Seiten gleichen Modus zusammenfassen."""
    parts, i = [], 0
    while i < len(modes):
        j = i
        while j + 1 < len(modes) and modes[j + 1] == modes[i]:
            j += 1
        pages = f"S. {i + 1}" if i == j else f"S. {i + 1}–{j + 1}"
        parts.append(f"{pages} {LABEL.get(modes[i], modes[i])}")
        i = j + 1
    return ", ".join(parts)

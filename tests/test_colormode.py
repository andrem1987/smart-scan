"""Automatischer Farbmodus: Farbe nur, wo sie gebraucht wird."""
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "processor"))
from smartscan_processor import colormode  # noqa: E402

DPI = 300


def page():
    """A4 bei 300 dpi, weißes Papier mit Fließtext in Schwarz."""
    img = np.full((3508, 2480, 3), 255, np.uint8)
    for line in range(40):
        y = 300 + line * 70
        cv2.putText(img, "Sehr geehrte Damen und Herren, anbei die Rechnung 2026", (200, y),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.4, (20, 20, 20), 3, cv2.LINE_AA)
    return img


def fringe(img):
    """Farbsäume wie beim Zeilensensor: Kanäle um 1 px gegeneinander versetzt."""
    out = img.copy()
    out[:, 1:, 0] = img[:, :-1, 0]
    out[1:, :, 2] = img[:-1, :, 2]
    return out


def test_text_only_is_bw():
    mode, m = colormode.classify(page(), DPI)
    assert mode == "bw", m


def test_color_fringes_do_not_count():
    mode, m = colormode.classify(fringe(page()), DPI)
    assert mode == "bw", m


def test_logo_keeps_color():
    img = page()
    cv2.rectangle(img, (200, 80), (420, 220), (40, 40, 200), -1)       # rotes Logo ~ 19 × 12 mm
    mode, m = colormode.classify(img, DPI)
    assert mode == "color", m


def test_blue_signature_keeps_color():
    img = page()
    pts = np.array([[300 + i * 6, 3200 + int(40 * np.sin(i / 6))] for i in range(120)], np.int32)
    cv2.polylines(img, [pts], False, (170, 60, 20), 6, cv2.LINE_AA)    # blaue Tinte, ~0,5 mm Strich
    mode, m = colormode.classify(img, DPI)
    assert mode == "color", m


def test_gray_photo_is_gray():
    img = page()
    ramp = np.tile(np.linspace(70, 200, 600, dtype=np.uint8), (400, 1))
    img[2900:3300, 1600:2200] = ramp[..., None]                          # S/W-Foto ~ 5 × 3,4 cm
    mode, m = colormode.classify(img, DPI)
    assert mode == "gray", m
    assert colormode.classify(img, DPI, allow_gray=False)[0] == "bw"


def test_summary():
    assert colormode.summary(["color", "bw", "bw", "gray"]) == "S. 1 Farbe, S. 2–3 S/W, S. 4 Graustufen"


def test_highlighter_over_text_keeps_color():
    img = page()
    for y in (370, 580):
        cv2.rectangle(img, (190, y - 50), (1500, y + 12), (80, 240, 250), -1)   # gelber Textmarker
    for line in range(40):
        cv2.putText(img, "Sehr geehrte Damen und Herren, anbei die Rechnung 2026", (200, 300 + line * 70),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.4, (20, 20, 20), 3, cv2.LINE_AA)
    mode, m = colormode.classify(img, DPI)
    assert mode == "color", m


def test_compression_levels():
    from smartscan_processor.pipeline import compression
    assert compression({"optimize": 1, "jpeg_quality": 85}) == {"level": "normal", "optimize": 1, "jpeg_quality": 85, "max_dpi": None}
    assert compression({"compression": "klein", "jpeg_quality": 85})["jpeg_quality"] == 65
    m = compression({"compression": "minimal", "jpeg_quality": 40})
    assert m["optimize"] == 3 and m["jpeg_quality"] == 40 and m["max_dpi"] == 200

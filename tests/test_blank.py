"""Tests der Leerseitenerkennung mit synthetischen 300-dpi-Seiten.

    pip install opencv-python-headless numpy pytest
    PYTHONPATH=processor pytest tests/
"""
import cv2
import numpy as np
import pytest

from smartscan_processor.blank import BlankParams, analyze

W, H, DPI = 2480, 3508, 300
MM = DPI / 25.4


def page(bg=255):
    return np.full((H, W), bg, np.uint8)


def text(img, color=0, lines=40):
    for i in range(lines):
        cv2.putText(img, f"Lorem ipsum dolor sit amet {i}", (200, 300 + i * 75), cv2.FONT_HERSHEY_SIMPLEX, 1.6,
                    color, 3, cv2.LINE_AA)
    return img


def holes(img, right=True, ring=False, n=2):
    x = int((W - 12 * MM) if right else 12 * MM)
    ys = [H / 2 - 40 * MM, H / 2 + 40 * MM] if n == 2 else [H / 2 + d * MM for d in (-120, -40, 40, 120)]
    for y in ys:
        cv2.circle(img, (x, int(y)), int(3 * MM), 0, 6 if ring else -1)
    return img


def specks(img, k=150, seed=1):
    rng = np.random.default_rng(seed)
    for _ in range(k):
        cv2.circle(img, (int(rng.integers(0, W)), int(rng.integers(0, H))), 1, 0, -1)
    return img


CASES = {
    # name: (Bild, erwartet leer?)
    "Textseite": (lambda: text(page()), False),
    "Lineart-Rückseite mit Lochung": (lambda: specks(holes(page())), True),
    "4-fach-Lochung als Ringe": (lambda: specks(holes(page(), ring=True, n=4), 250), True),
    "Durchscheinen (Graustufen)": (lambda: text(page(235), color=205), True),
    "Randschatten": (lambda: cv2.line(holes(page()), (W - int(3 * MM), 0), (W - int(3 * MM), H), 0, 3), True),
    "Nur Unterschrift": (lambda: cv2.polylines(holes(page()), [np.array([[1400 + i * 4, 3000 + int(40 * np.sin(i / 6))]
                                                                      for i in range(150)])], False, 0, 4), False),
    "Kurze Notiz": (lambda: cv2.putText(holes(page()), "OK", (1200, 1500), cv2.FONT_HERSHEY_SCRIPT_SIMPLEX, 3, 0, 5),
                    False),
}


@pytest.mark.parametrize("name", list(CASES))
def test_blank_detection(name):
    make, expected_blank = CASES[name]
    res, _ = analyze(make(), DPI, BlankParams.from_profile({}))
    assert res.blank == expected_blank, f"{name}: {res.reason} {res.metrics}"


def test_holes_are_reported():
    res, _ = analyze(holes(page(), n=4), DPI, BlankParams.from_profile({}))
    assert res.metrics["holes"] == 4

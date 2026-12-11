import os, sys
import cv2
import numpy as np
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "processor"))
from smartscan_processor import deskew  # noqa: E402

DPI = 300
W, H = int(210 / 25.4 * DPI), int(297 / 25.4 * DPI)


def page(lines=40, holes=True, photo=False, seed=1):
    rng = np.random.default_rng(seed)
    img = np.full((H, W), 245, np.uint8)
    y = 320
    for i in range(lines):
        x = 250
        while x < W - 400:
            wl = int(rng.integers(60, 260))
            cv2.putText(img, "Rechnung"[: max(2, wl // 40)], (x, y), cv2.FONT_HERSHEY_SIMPLEX, 1.3, 30, 3, cv2.LINE_AA)
            x += wl + 40
        y += 75
        if y > H - 300:
            break
    if photo:
        cv2.rectangle(img, (300, 300), (1500, 1200), 60, -1)
    if holes:   # Lochung am linken Rand
        for cy in (H // 2 - 470, H // 2 + 470):
            cv2.circle(img, (110, cy), 36, 20, -1)
    return img


def skewed(img, a):
    return deskew.rotate(img, a)


@pytest.mark.parametrize("a", [-9.0, -3.2, -0.7, 0.35, 1.5, 6.4, 14.0])
def test_angles(a):
    sk = deskew.estimate(skewed(page(), a), DPI)
    assert sk.confident, sk
    assert abs(sk.angle + a) < 0.12, sk


def test_landscape_page_rotated_90():
    img = cv2.rotate(page(), cv2.ROTATE_90_CLOCKWISE)
    sk = deskew.estimate(skewed(img, 2.0), DPI)
    assert sk.confident and sk.axis == "cols", sk
    assert abs(sk.angle + 2.0) < 0.15, sk


def test_blank_and_photo_left_alone():
    blank = np.full((H, W), 245, np.uint8)
    assert not deskew.estimate(blank, DPI).confident
    photo = np.full((H, W), 245, np.uint8)
    cv2.circle(photo, (W // 2, H // 2), 700, 70, -1)
    assert not deskew.estimate(photo, DPI).confident


def test_back_side_takes_front_angle():
    d = deskew.SheetDeskewer()
    _, f = d.process(skewed(page(), 2.5), DPI, {"sheet": 1, "side": "front"})
    back = np.full((H, W), 245, np.uint8)
    cv2.putText(back, "ok", (900, 2000), cv2.FONT_HERSHEY_SIMPLEX, 2, 30, 4)
    _, b = d.process(back, DPI, {"sheet": 1, "side": "back"})
    assert f.confident and b.confident and b.reason == "von Vorderseite übernommen"
    assert abs(b.angle - (-f.angle)) < 1e-6


def test_correction_straightens():
    img = skewed(page(), 4.0)
    sk = deskew.estimate(img, DPI)
    fixed = deskew.rotate(img, sk.angle)
    assert abs(deskew.estimate(fixed, DPI).angle) < 0.1

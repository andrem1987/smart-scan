import os, sys
import cv2
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "processor"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "common"))
from smartscan_processor.pipeline import clean_edges, trim_bottom  # noqa: E402

DPI = 300
MM = DPI / 25.4


def scan_with_band():
    h, w = int(305 * MM), int(210 * MM)   # Blatt 297 mm + 8 mm Hintergrund
    img = np.full((h, w), 255, np.uint8)
    cv2.rectangle(img, (int(20 * MM), int(100 * MM)), (int(190 * MM), int(108 * MM)), 0, -1)   # schwarzer Balken im Dokument
    cv2.putText(img, "Summe", (int(20 * MM), int(280 * MM)), cv2.FONT_HERSHEY_SIMPLEX, 3, 0, 6)
    y0 = int(297 * MM)
    band = img[y0:]
    band[:] = 0
    band[:, ::7] = 255; band[:, 3::11] = 255   # Streifen wie im Lineart-Scan
    img[:, w - 6:] = 0                          # dunkle Kante rechts
    return img


def test_band_removed_and_a4():
    img = clean_edges(scan_with_band(), DPI)
    assert img.shape[0] <= int(297 * MM) and img.shape[0] >= int(294 * MM)
    assert img[:, -10:].min() == 255                     # rechte Kante übermalt
    assert (img[int(104 * MM), int(100 * MM)] == 0)      # Balken im Dokument bleibt
    assert img[int(275 * MM):int(282 * MM)].min() == 0   # Text unten bleibt
    a4 = trim_bottom(img, DPI, 297)
    assert abs(a4.shape[0] / MM - 297) < 0.5
    assert a4[-int(5 * MM):].min() == 255                # unten nur Papier


def test_clean_page_untouched():
    img = np.full((int(297 * MM), int(210 * MM)), 250, np.uint8)
    cv2.putText(img, "Text", (300, 3400), cv2.FONT_HERSHEY_SIMPLEX, 3, 0, 6)
    assert clean_edges(img, DPI) is img


def test_gray_noise_band_removed_document_block_kept():
    rng = np.random.default_rng(3)
    h, w = int(301 * MM), int(210 * MM)
    img = np.full((h, w), 250, np.uint8)
    cv2.putText(img, "Impressum", (int(20 * MM), int(285 * MM)), cv2.FONT_HERSHEY_SIMPLEX, 2, 0, 4)
    y0 = int(297 * MM)
    noise = rng.integers(120, 255, size=(h - y0, w)).astype(np.uint8)   # graues Rauschen hinter dem Blattende
    img[y0:] = noise
    img[int(280 * MM):y0, int(120 * MM):int(138 * MM)] = 0               # schwarzer Block im Dokument bis zum Blattende
    out = clean_edges(img, DPI)
    assert out.shape[0] < y0
    assert out[int(286 * MM) - 40:int(286 * MM), :].min() == 0           # Text bleibt
    assert out[int(282 * MM):int(294 * MM), int(122 * MM):int(136 * MM)].max() == 0   # Block bleibt erhalten

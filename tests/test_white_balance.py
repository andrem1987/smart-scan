import os, sys
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "processor"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "common"))
from smartscan_processor.pipeline import white_balance  # noqa: E402


def page(paper_bgr):
    img = np.full((600, 400, 3), paper_bgr, np.uint8)
    img[100:140, 50:200] = (40, 46, 197)   # rotes Logo
    img[300:310, 50:350] = (30, 30, 30)    # Text
    return img


def test_blue_cast_removed():
    out, paper = white_balance(page((252, 236, 231)))
    assert paper == (231, 236, 252)
    b, g, r = out[400, 200]
    assert max(b, g, r) - min(b, g, r) <= 2           # Papier neutral
    assert out[120, 100][2] > 200 and out[120, 100][0] < 60   # Rot bleibt rot
    assert out[305, 100].max() < 40                    # Schwarz bleibt schwarz


def test_neutral_and_colored_paper_untouched():
    assert white_balance(page((248, 248, 248)))[1] is None
    assert white_balance(page((150, 235, 250)))[1] is None   # gelbes Papier
    gray = np.full((100, 100), 200, np.uint8)
    assert white_balance(gray)[0] is gray


def test_lift_background_removes_show_through_keeps_content():
    from smartscan_processor.pipeline import lift_background
    img = np.full((1200, 900, 3), (246, 244, 240), np.uint8)
    img[:, 450:] = (238, 236, 232)                         # ungleichmäßig ausgeleuchtet
    img[900:960, 100:800] = (226, 224, 220)                # durchscheinende Rückseite (blass, grau)
    img[100:400, 100:500] = (40, 46, 197)                  # großes rotes Logo
    img[500:520, 100:800] = (30, 30, 30)                   # Text
    img[600:615, 100:800] = (175, 175, 175)                # Bleistift
    img[700:740, 100:800] = (120, 240, 250)                # gelber Textmarker
    out = lift_background(img, "normal")
    assert out[930, 400].min() >= 250                      # Durchscheinen weg
    assert out[50, 200].min() >= 250 and out[50, 700].min() >= 250   # Papier überall weiß
    assert out[250, 300][2] > 190 and out[250, 300][0] < 70          # Logo bleibt
    assert out[510, 400].max() < 50                        # Text bleibt
    assert out[607, 400].max() < 200                       # Bleistift bleibt sichtbar
    b, g, r = out[720, 400].astype(int)
    assert r - b > 80                                      # Textmarker bleibt gelb
    assert lift_background(img, "aus") is img

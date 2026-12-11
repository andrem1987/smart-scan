import os, sys
import cv2
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "processor"))
from smartscan_processor.holes import find_holes, remove_holes  # noqa: E402

DPI = 300
MM = DPI / 25.4
W, H = int(210 * MM), int(297 * MM)


def blank():
    img = np.full((H, W), 248, np.uint8)
    for i in range(30):   # Fließtext in der Mitte
        cv2.putText(img, "Lorem ipsum dolor sit amet", (int(30 * MM), int((40 + i * 7) * MM)), cv2.FONT_HERSHEY_SIMPLEX, 1.6, 30, 3)
    return img


def hole(img, x_mm, y_mm, ring=False, val=110):
    c, r = (int(x_mm * MM), int(y_mm * MM)), int(2.75 * MM)
    if ring:   # weißer Scannerhintergrund: nur Schattenring
        cv2.circle(img, c, r, 90, int(0.5 * MM))
    else:
        cv2.circle(img, c, r, val, -1)


def centers(holes):
    return sorted((round((h["x"] + h["w"] / 2) / MM), round((h["y"] + h["h"] / 2) / MM)) for h in holes)


def test_two_and_four_hole():
    img = blank()
    for y in (108.5, 188.5):
        hole(img, 12, y)
    assert len(find_holes(img, DPI)) == 2
    img = blank()
    for y in (67.5, 108.5, 188.5, 229.5):
        hole(img, 12, y)
    assert len(find_holes(img, DPI)) == 4


def test_double_punched_overlapping_and_adjacent():
    img = blank()
    hole(img, 12, 108.5); hole(img, 12, 112.0)     # überlappend (3,5 mm versetzt)
    hole(img, 12, 188.5); hole(img, 12, 195.0)     # knapp daneben, berührt sich fast
    found = find_holes(img, DPI)
    out, _ = remove_holes(img, DPI)
    zone = out[int(95 * MM):int(205 * MM), int(5 * MM):int(20 * MM)]
    assert zone.min() > 200, found                 # alles weg
    assert any(h["circles"] >= 2 for h in found)


def test_ring_hole_and_right_side():
    img = blank()
    hole(img, 12, 108.5, ring=True)
    hole(img, 198, 188.5)                          # Rückseite: rechts
    out, found = remove_holes(img, DPI)
    assert len(found) == 2
    assert out[int(103 * MM):int(114 * MM), int(6 * MM):int(18 * MM)].min() > 200


def test_content_near_edge_is_kept():
    img = blank()
    cv2.rectangle(img, (int(9 * MM), int(60 * MM)), (int(15 * MM), int(66 * MM)), 20, -1)        # gefülltes Kästchen
    cv2.circle(img, (int(12 * MM), int(80 * MM)), int(1 * MM), 20, -1)                            # kleiner Aufzählungspunkt
    cv2.putText(img, "Ab", (int(6 * MM), int(140 * MM)), cv2.FONT_HERSHEY_SIMPLEX, 2.2, 20, 6)  # Text am Rand
    cv2.circle(img, (int(14 * MM), int(250 * MM)), int(8 * MM), 60, -1)                           # großes rundes Logo
    cv2.rectangle(img, (int(8 * MM), int(200 * MM)), (int(200 * MM), int(205 * MM)), 40, -1)      # Balken
    assert find_holes(img, DPI) == []
    out, _ = remove_holes(img, DPI)
    assert np.array_equal(out, img)


def test_line_through_hole_is_continued():
    img = blank()
    cv2.line(img, (0, int(108.5 * MM)), (W, int(108.5 * MM)), 20, 3)
    hole(img, 12, 108.5)
    out, found = remove_holes(img, DPI)
    assert len(found) == 1
    assert out[int(108.5 * MM) - 3:int(108.5 * MM) + 4, int(12 * MM)].min() < 128   # Linie läuft weiter


def test_bilevel_stays_bilevel():
    img = blank()
    hole(img, 12, 108.5, val=0)
    bw = np.where(img < 160, 0, 255).astype(np.uint8)
    out, found = remove_holes(bw, DPI)
    assert len(found) == 1 and set(np.unique(out)) <= {0, 255}


def test_double_hole_touching_vertical_text_column():
    """Wie bei Bankbriefen: Firmenangaben senkrecht am linken Rand, die Lochung berührt die Schrift."""
    img = blank()
    col = np.full((int(9 * MM), int(120 * MM)), 248, np.uint8)
    for i in range(2):
        cv2.putText(col, "Muster Bank AG - Sitz Musterstadt - HRB 1747 - AG Musterstadt", (5, int((3.5 + i * 4) * MM)), cv2.FONT_HERSHEY_SIMPLEX, 0.9, 30, 2)
    rot = cv2.rotate(col, cv2.ROTATE_90_COUNTERCLOCKWISE)
    y0, x0 = int(60 * MM), int(3 * MM)
    img[y0:y0 + rot.shape[0], x0:x0 + rot.shape[1]] = np.minimum(img[y0:y0 + rot.shape[0], x0:x0 + rot.shape[1]], rot)
    for cx in (13.0, 15.0):                       # doppelt gelocht, überlappt die Schrift
        cv2.circle(img, (int(cx * MM), int(108.5 * MM)), int(2.75 * MM), 140, -1)
    out, found = remove_holes(img, DPI)
    assert len(found) == 1
    assert out[int(106.5 * MM):int(110.5 * MM), int(12 * MM):int(16 * MM)].min() > 200   # Loch weg
    far = slice(int(70 * MM), int(95 * MM)), slice(x0, x0 + rot.shape[1])
    assert np.array_equal(out[far], img[far])                                          # Schrift unverändert


def test_bold_logo_letters_at_top_are_not_holes():
    for color in ((40, 40, 160), (60, 60, 60)):   # rot und grau
        img = cv2.cvtColor(blank(), cv2.COLOR_GRAY2BGR)
        for x_mm, top_mm in ((120, 6), (95, 9), (25, 7)):   # links: üblicher Heftrand
            cv2.putText(img, "BAU KING", (int(x_mm * MM), int((top_mm + 9) * MM)), cv2.FONT_HERSHEY_DUPLEX, 4.2, color, 36)
            cv2.putText(img, "BAU", (int(x_mm * MM), int((top_mm + 20) * MM)), cv2.FONT_HERSHEY_TRIPLEX, 3.0, color, 28)
        assert find_holes(img, DPI) == []
        assert find_holes(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), DPI) == []


def test_landscape_punched_pair_at_top():
    img = blank()
    for x in (65, 145):          # 2-fach, 80 mm Abstand, an der oberen Kante
        hole(img, x, 12)
    assert len(find_holes(img, DPI)) == 2
    img = blank()
    hole(img, 65, 12)            # einzelner runder Fleck oben → kein Loch
    assert find_holes(img, DPI) == []

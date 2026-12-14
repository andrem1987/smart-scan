"""Testseiten für den Scanner-Simulator – mit Pillow gezeichnet, wie echte Scans:
leicht schief, Papier nicht ganz weiß, etwas Rauschen, Lochungen auf der Rückseite,
unten ein Streifen Leerfläche (Zugabe), wenn keine automatische Längenerkennung aktiv ist.

Ein Stapel ist eine Liste von Blättern (Vorderseite, Rückseite); jede Seite ist eine
Zeichenfunktion ``draw(d, u)`` mit Pillow-ImageDraw ``d`` und Hilfsobjekt ``u`` (mm → px, Schrift).
"""
from __future__ import annotations

import random
from datetime import date

from PIL import Image, ImageDraw, ImageFilter, ImageFont

STACKS = {
    "gemischt": "Gemischter Stapel: Brief mit Farblogo und Unterschrift, Rechnung mit grauer Tabelle, "
                "eine Seite auf dem Kopf, eine Fotoseite – Rückseiten leer bzw. mit Notiz",
    "trennblatt": "Zwei Dokumente, getrennt durch ein beidseitig leeres Blatt (für „Stapel aufteilen“)",
    "text": "Nur Textseiten (Anzahl einstellbar) – z. B. für Leistungstests",
    "leer": "Ein Blatt mit leerer Vorderseite – zum Testen der Leerseitenerkennung",
}

SENTENCES = (
    "Sehr geehrte Damen und Herren, vielen Dank für Ihre Anfrage vom vergangenen Monat.",
    "Anbei erhalten Sie die gewünschten Unterlagen zur weiteren Bearbeitung.",
    "Bitte überweisen Sie den offenen Betrag innerhalb von 14 Tagen auf das unten genannte Konto.",
    "Für Rückfragen stehen wir Ihnen montags bis freitags von 8 bis 18 Uhr zur Verfügung.",
    "Die Vertragslaufzeit verlängert sich automatisch um zwölf Monate, sofern nicht gekündigt wird.",
    "Wir weisen darauf hin, dass dieses Schreiben maschinell erstellt wurde und ohne Unterschrift gültig ist.",
    "Ihre Kundennummer lautet 4711-0815; bitte geben Sie diese bei allen Zahlungen an.",
)


class U:
    """mm → Pixel und Schriften in mm-Größe."""

    def __init__(self, dpi: int):
        self.dpi = dpi
        self._fonts: dict = {}

    def __call__(self, mm: float) -> int:
        return int(round(mm * self.dpi / 25.4))

    def font(self, size_mm: float, bold: bool = False):
        px = max(6, self(size_mm))
        key = (px, bold)
        if key not in self._fonts:
            self._fonts[key] = _load_font(px, bold)
        return self._fonts[key]


FONT_DIRS = ("/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/dejavu", "/usr/share/fonts/TTF")


def _load_font(px: int, bold: bool):
    """DejaVu (Umlaute, €) – sonst Pillows eingebaute Schrift."""
    import os
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    for d in FONT_DIRS:
        path = os.path.join(d, name)
        if os.path.exists(path):
            return ImageFont.truetype(path, px)
    try:
        return ImageFont.load_default(size=px)
    except TypeError:   # Pillow < 10.1
        return ImageFont.load_default()


def _text(d, u, x, y, s, size=3.6, fill=(25, 25, 25), bold=False):
    d.text((u(x), u(y)), s, font=u.font(size, bold), fill=fill)


def _body(d, u, y, lines, x=25, size=3.4, step=6.2, width=160):
    n = 0
    for i in range(lines):
        s = SENTENCES[i % len(SENTENCES)]
        if u.font(size).getlength(s) > u(width):
            s = s[: int(len(s) * u(width) / u.font(size).getlength(s)) - 1] + "-"
        _text(d, u, x, y + n * step, s, size)
        n += 1
    return y + n * step


# ----------------------------------------------------------------- Seiten
def letter(d, u):
    d.rounded_rectangle([u(25), u(18), u(55), u(36)], radius=u(3), fill=(200, 45, 45))
    _text(d, u, 29, 22, "Stadt", 5, fill=(255, 255, 255), bold=True)
    _text(d, u, 60, 22, "Stadtwerke Lüneburg GmbH", 5, bold=True)
    for i, s in enumerate(("Herrn Max Mustermann", "Musterweg 12", "21335 Lüneburg")):
        _text(d, u, 25, 55 + i * 5.5, s, 3.6)
    _text(d, u, 140, 80, f"Lüneburg, {date.today():%d.%m.%Y}", 3.4)
    _text(d, u, 25, 95, "Ihre Jahresabrechnung 2026", 4.4, bold=True)
    y = _body(d, u, 108, 14)
    _text(d, u, 25, y + 6, "Mit freundlichen Grüßen", 3.4)
    pts = [(u(30 + i * 1.2), u(y + 22 + 4 * ((i * 37) % 7 - 3) / 3)) for i in range(40)]
    d.line(pts, fill=(30, 60, 170), width=max(2, u(0.5)), joint="curve")   # Unterschrift in blauer Tinte
    _text(d, u, 25, y + 30, "Erika Beispiel, Kundenservice", 3.2)


def invoice(d, u):
    _text(d, u, 25, 20, "RECHNUNG Nr. 2026-0815", 6, bold=True)
    _text(d, u, 25, 32, "Telekom Deutschland GmbH · Kundennummer 4711-0815", 3.4)
    x0, x1, y = u(25), u(185), 50
    d.rectangle([x0, u(y), x1, u(y + 8)], fill=(205, 205, 205))   # graue Kopfzeile
    for x, h in ((27, "Pos."), (42, "Leistung"), (140, "Menge"), (165, "Betrag")):
        _text(d, u, x, y + 2, h, 3.4, bold=True)
    items = [("Grundgebühr MagentaZuhause L", "1", "44,95 €"), ("Router-Miete", "1", "6,95 €"),
             ("Verbindungen ins Ausland", "12", "3,48 €"), ("Gutschrift Treuebonus", "1", "-5,00 €")]
    for i, (a, n, b) in enumerate(items):
        yy = y + 10 + i * 8
        if i % 2:
            d.rectangle([x0, u(yy - 1), x1, u(yy + 6)], fill=(235, 235, 235))
        _text(d, u, 27, yy, str(i + 1), 3.4)
        _text(d, u, 42, yy, a, 3.4)
        _text(d, u, 145, yy, n, 3.4)
        _text(d, u, 165, yy, b, 3.4)
    yy = y + 10 + len(items) * 8 + 4
    d.line([x0, u(yy), x1, u(yy)], fill=(40, 40, 40), width=max(1, u(0.3)))
    _text(d, u, 120, yy + 3, "Gesamtbetrag:", 3.8, bold=True)
    _text(d, u, 165, yy + 3, "50,38 €", 3.8, bold=True)
    _body(d, u, yy + 20, 8)


def text_page(n):
    def draw(d, u):
        _text(d, u, 25, 20, f"Testdokument – Seite {n}", 5, bold=True)
        _body(d, u, 35, 36)
    return draw


def upside_down(d, u):
    """Wird nach dem Zeichnen um 180° gedreht (Seite falsch herum eingelegt)."""
    _text(d, u, 25, 20, "Kündigungsbestätigung", 5, bold=True)
    _body(d, u, 35, 20)
upside_down.rotate = 180


def photo(d, u):
    _text(d, u, 25, 20, "Schadensmeldung – Foto", 5, bold=True)
    x0, y0, w, h = u(25), u(35), u(160), u(110)
    for i in range(h):   # „Foto“: Himmel, Wiese, Sonne
        t = i / h
        c = (int(90 + 80 * t), int(150 + 60 * t), int(230 - 40 * t)) if t < .6 else (int(70 + 40 * t), int(140 + 30 * t), 60)
        d.line([x0, y0 + i, x0 + w, y0 + i], fill=c)
    d.ellipse([x0 + u(110), y0 + u(12), x0 + u(135), y0 + u(37)], fill=(250, 210, 60))
    d.rectangle([x0 + u(30), y0 + u(55), x0 + u(80), y0 + u(95)], fill=(160, 70, 50))
    _body(d, u, 155, 10)


def note(d, u):
    _text(d, u, 70, 190, "Notiz: bitte bis Freitag bezahlen!", 4.6, fill=(40, 40, 40))


def blank(d, u):
    pass


def stack(name: str, sheets: int = 3) -> list[tuple]:
    """→ [(Vorderseite, Rückseite), …]"""
    if name == "text":
        return [(text_page(i + 1), blank) for i in range(max(1, min(int(sheets or 3), 200)))]
    if name == "trennblatt":
        return [(letter, blank), (text_page(2), blank), (blank, blank), (invoice, note)]
    if name == "leer":
        return [(blank, blank)]
    return [(letter, blank), (invoice, note), (upside_down, blank), (photo, blank)]


def render(draw, dpi: int, width_mm: float, height_mm: float, auto_length: bool, mode: str, seed: int,
           side: str) -> Image.Image:
    """Seite als Scan: A4-Blatt auf Scanbereich (Breite × Höhe inkl. Zugabe), Farbmodus wie gewünscht."""
    rng = random.Random(seed)
    u = U(dpi)
    paper_h = 297
    page_h = paper_h if auto_length else max(paper_h, height_mm)
    W, H = u(width_mm), u(page_h)
    paper = (246, 244, 238)
    sheet = Image.new("RGB", (u(210), u(paper_h)), paper)
    d = ImageDraw.Draw(sheet)
    draw(d, u)
    if getattr(draw, "rotate", 0):
        sheet = sheet.rotate(draw.rotate)
    # Lochung (Abheftung) – auf der Rückseite gespiegelt
    hx = u(12) if side == "front" else u(198)
    hole = (35, 35, 35)
    for y in (paper_h / 2 - 40, paper_h / 2 + 40):
        cx, cy, r = hx, u(y), u(3)
        ImageDraw.Draw(sheet).ellipse([cx - r, cy - r, cx + r, cy + r], fill=hole)
    # leicht schief eingezogen
    sheet = sheet.rotate(rng.uniform(-0.8, 0.8), resample=Image.BICUBIC, expand=False, fillcolor=paper)
    canvas = Image.new("RGB", (W, H), (222, 222, 218))   # Hintergrundplatte des Scanners neben/unter dem Blatt
    canvas.paste(sheet, (max(0, (W - sheet.width) // 2), 0))
    # Sensor-Rauschen und minimale Unschärfe wie bei einem echten Scan
    canvas = canvas.filter(ImageFilter.GaussianBlur(radius=max(0.3, dpi / 600)))
    noise = Image.effect_noise((W, H), 6).convert("RGB")
    canvas = Image.blend(canvas, noise, 0.04)
    m = (mode or "Gray").lower()
    if m.startswith("color") or "24" in m:
        return canvas
    gray = canvas.convert("L")
    if m.startswith("lineart") or m.startswith("halftone") or m.startswith("binary") or m.startswith("black"):
        return gray.point(lambda v: 255 if v > 150 else 0).convert("1")
    return gray

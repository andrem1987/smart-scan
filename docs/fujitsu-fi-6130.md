# Fujitsu fi-6130: Werte und Begründungen

Grundlage: das bisherige scanbd-Script und der Quelltext des SANE-Backends `fujitsu.c` (Optionen, Wertebereiche) sowie `sanei_magic.c` (Leerseitenerkennung `swskip`).

| Option | bisher | neu | Begründung |
|---|---|---|---|
| `--source` | `ADF Duplex` | `ADF Duplex` bzw. `ADF Front` | Bei „Nur Vorderseite“ wird gar nicht erst die Rückseite gescannt (schneller, halbe Datenmenge). |
| `--mode` | Lineart/Color/Gray/Halftone | **Gray** für S/W, Color, Gray; Lineart/Halftone optional | „S/W“ wird in Graustufen gescannt und im Processor mit Hintergrundausgleich binarisiert. Ergebnis: sauberere Schrift, bessere OCR, kein Punkte-Rauschen durch Durchscheinen, Lochungen erscheinen nicht als schwarze Flecken. Die PDFs bleiben klein (1-Bit). |
| `--resolution` | 300 | 300 | Optimum für Tesseract. 200 dpi spart bei Farbe Platz, verschlechtert aber OCR bei kleiner Schrift. |
| `--swskip` | 8 | **nicht mehr genutzt** | Siehe unten. |
| `--ald` | nur Funktion 5 | Profil „Belege / Auto-Länge“ | Automatische Längenerkennung + maximale Breite + `swcrop`, damit Belege nicht als A4 mit viel Weiß enden. |
| `--brightness` / `--contrast` | 15 / 7 | 0 / 0 | Bereich ist −127…127; die Werte waren also sehr dezent. Der Processor normalisiert ohnehin auf die Papierhelligkeit. Für Hardware-Lineart ist `--threshold` der wirksamere Regler. |
| `--prepick` | On | On | Nächstes Blatt wird vorgezogen → höherer Durchsatz. |
| `--sleeptimer` | 5 | 5 | Minuten bis zum Energiesparmodus; der Tastendruck weckt den Scanner zuverlässig. |
| `--buffermode` | – | **On** | Scanner liest Seiten zügig in den internen Speicher → gleichmäßiger Einzug, besonders bei Duplex über USB 2.0 am Pi. Nachteil: Solange der Pi noch Seiten abholt, läuft der Scan weiter – ein in dieser Zeit eingelegtes Blatt wird angehängt. Wer oft nachlegt, setzt im Profil „Off“. |
| `--df-action` | – | **Stop** | Der fi-6130 hat Ultraschall-Doppeleinzugserkennung. Mit „Stop“ hält er an, statt still eine Seite zu verlieren. Bei Dokumenten mit aufgeklebten Belegen/Post-its im Profil auf `Continue` stellen. |
| `--page-width/-height`, `-x/-y` | 210/297 | 210 / 297 **+ 10 mm**, dazu `--ald=yes` | Exakt 297 mm schneidet unten ab, weil Blätter nie millimetergenau einlaufen. Mit Zugabe und automatischer Längenerkennung stoppt der Scanner am echten Papierende. Ohne `ald` entfernt der Processor eine leere Zugabe wieder. Beides im Profil einstellbar. |

## Warum `swskip` Lochungen nicht verträgt

`sanei_magic_isBlank2` (vom Fujitsu-Backend genutzt):

- teilt die Seite in Blöcke von ½ × ½ Zoll,
- überspringt nur ¼ Zoll **links und oben**,
- und gibt „nicht leer“ zurück, sobald **ein einziger Block** im Mittel dunkler ist als der Schwellwert.

Ein Lochungsloch (Ø ≈ 6 mm) erscheint im Lineart-Modus schwarz und füllt ≈ 18 % eines ½-Zoll-Blocks. Mit `swskip 8` bleibt jede gelochte Rückseite erhalten. Auf der Rückseite liegen die Löcher außerdem rechts – genau dort, wo nichts ausgeblendet wird. Ein höherer Wert (> 18) würde zwar die Löcher überstimmen, aber auch kurze Notizen oder Unterschriften verwerfen.

Eine Simulation mit denselben synthetischen Seiten wie in `tests/test_blank.py` ergab: gelochte leere Rückseite → höchster Block 18,6 % → mit `swskip 8` „nicht leer“. Die neue Erkennung meldet dieselbe Seite als leer und behält Seiten mit nur einer Unterschrift oder einem „OK“.

## Tasten

Das Backend stellt folgende Sensoren bereit (abhängig vom Firmwarestand): `scan`, `email` (= „Send to“), `function` (Ziffer am Display), `page-loaded`, `power-save`, `cover-open`, `double-feed` u. a. smart-scan liest alle Sensoren mit `SANE_CAP_HARD_SELECT` aus. Boolesche Sensoren, die keinen Zustand beschreiben, gelten als Tasten. `function` wird beim Tastendruck mitgeliefert.

## Gerätename

Meldet der Scanner eine Seriennummer, benennt das Backend ihn `fujitsu:fi-6130dj:<Seriennummer>`. Der Name bleibt dann beim Umstecken gleich, und mehrere fi-6130 lassen sich unterscheiden. Ohne Seriennummer heißt das Gerät `fujitsu:libusb:<Bus>:<Gerät>` – dieser Name kann sich nach dem Umstecken ändern; dann den Scanner im Wizard neu zuordnen.

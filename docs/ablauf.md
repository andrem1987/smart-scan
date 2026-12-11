# Ablauf eines Scans

Ein Scan läuft über drei Stationen: Der **Agent** am Raspberry Pi scannt, der **Processor** bereitet auf, der **Controller** koordiniert, zeigt den Fortschritt und legt die fertigen Dateien in den Speicherzielen ab. Am Beispiel eines Tastendrucks am fi-6130:

```mermaid
flowchart TD
    A["1 · Taste gedrückt<br/><small>Agent liest Taste und Function</small>"]:::agent
    B["2 · Job anlegen<br/><small>Belegung wählt das Profil</small>"]:::controller
    C["3 · Scannen<br/><small>scanimage, Seiten in den Spool</small>"]:::agent
    D["4 · Hochladen<br/><small>Seiten an den Controller</small>"]:::agent
    E["5 · Leerseiten prüfen<br/><small>Rückseiten und Trennblätter</small>"]:::processor
    F["6 · Aufbereiten und OCR<br/><small>Bild verbessern, PDF erzeugen</small>"]:::processor
    G["7 · Ablegen<br/><small>Nextcloud, SMB, Paperless …</small>"]:::controller
    A --> B --> C --> D --> E --> F --> G

    classDef agent fill:#E1F5EE,stroke:#0F6E56,color:#085041
    classDef controller fill:#EEEDFE,stroke:#534AB7,color:#3C3489
    classDef processor fill:#FAECE7,stroke:#993C1D,color:#712B13
```

<sub>Grün = Agent (Pi) · Lila = Controller · Orange = Processor</sub>

Die Zustände in Klammern erscheinen so in der Weboberfläche.

## 1. Auslöser (Agent)

Der Agent fragt die Sensoren des Scanners laufend ab. Beim Drücken von „Scan“ liest er gleichzeitig die **Function-Nummer** am Display mit (1–9, C). Andere Auslöser münden in denselben Ablauf:

- der Button „Scannen“ in der Weboberfläche,
- eine Profil-Kachel auf dem Dashboard,
- „Automatisch scannen beim Einlegen“ (Sensor `page-loaded`).

## 2. Job anlegen (Controller)

Der Agent meldet Taste und Function an den Controller. Der sucht in der **Tastenbelegung** des Scanners das passende Profil und legt einen Job an. Dabei friert er die Profileinstellungen ein, damit spätere Änderungen am Profil diesen Scan nicht mehr beeinflussen. Außerdem zählt er die laufende Nummer `{seq}` hoch. *(Wartet auf Scanner)*

Ist der Controller nicht erreichbar, nutzt der Agent die zuletzt geladene Belegung und scannt trotzdem (Offline-Modus).

## 3. Scannen (Agent)

Aus Profil und Geräte-Optionen baut der Agent den `scanimage`-Befehl, etwa Duplex, 300 dpi, A4 plus Zugabe und `ald`. Die Seiten landen als Bilder im lokalen **Spool** auf dem Pi. Jede Seite bekommt einen Vermerk, ob sie Vorder- oder Rückseite ist und zu welchem Blatt sie gehört.

- Optionen, die der Scanner nicht kennt, werden übersprungen.
- Lehnt der Treiber eine Option als inaktiv ab (z. B. `ht-type` außerhalb des Halbton-Modus), wiederholt der Agent den Scan ohne sie, bevor ein Blatt eingezogen wird.

*(Scannt)*

## 4. Hochladen (Agent → Controller)

Die Seiten gehen an den Controller. Ist er gerade nicht erreichbar, bleiben sie im Spool und werden später nachgeliefert. *(Überträgt → In Warteschlange)*

## 5. Leerseiten prüfen (Processor)

Der Processor holt sich den Job beim Controller ab – mit Seiten und Profileinstellungen, aber ohne Zugangsdaten der Speicherziele. Danach bewertet er jede Seite:

- **Leere Rückseiten** werden entfernt. Lochungen, Randschatten, Staub und durchscheinende Schrift zählen dabei nicht als Inhalt.
- **Grenzfälle** werden per Texterkennung geprüft. Findet Tesseract Wörter, bleibt die Seite.
- Bei **„Stapel aufteilen“** trennt ein beidseitig leeres Blatt den Stapel in mehrere Dokumente.

Vorschaubilder und die Analyse jeder Seite gehen an die Weboberfläche. Dort kann eine Entscheidung manuell korrigiert werden. *(Verarbeitung)*

## 6. Aufbereiten und OCR (Processor)

Jede Seite durchläuft diese Kette, jeder Schritt abhängig vom Profil:

| # | Schritt | Wirkung |
|---|---|---|
| 1 | Ränder bereinigen | Scannerhintergrund hinter dem Blattende und an schrägen Kanten entfernen |
| 2 | Lochungen entfernen | 2-/4-fach, auch doppelt gelocht; Linien laufen weiter |
| 3 | Weißabgleich | Farbstich entfernen (nur Farbe) |
| 4 | Hintergrund aufhellen | Papier reinweiß, Durchscheinen ausblenden (Farbe, Graustufen) |
| 5 | Gerade ausrichten | Schräglage bis ±20°, an den Textzeilen gemessen |
| 6 | Auf Format bringen | Zugabe wieder entfernen, exakt A4 usw. |
| 7 | S/W-Umwandlung | nur Modus „Schwarz/Weiß“: aus dem Graustufen-Scan |

Danach wird das PDF erzeugt. `ocrmypdf` dreht quer liegende oder auf dem Kopf stehende Seiten, legt die Textebene an und erzeugt PDF/A. Zum Schluss entstehen die weiteren Formate (TIFF, JPG/PNG, TXT), und Dateiname sowie Unterordner je Speicherziel werden aus den Vorlagen berechnet, z. B. `{date}_{title:.50}` – hier ist die erste Textzeile bekannt.

Alle Dateien gehen an den Controller; der Processor ist damit fertig und nimmt den nächsten Job.

## 7. Ablegen (Controller)

Der Controller legt die Dateien selbst in jedem **Speicherziel** des Profils ab, jeweils im vorberechneten Unterordner. Die Zugangsdaten liegen verschlüsselt auf dem Controller und verlassen ihn nicht. *(Ablage)*

- Schlägt eine Übertragung fehl, versucht er es erneut (`DELIVERY_RETRIES`, Standard 3, mit wachsender Pause).
- Mehrere Jobs werden parallel abgelegt (`DELIVERY_WORKERS`, Standard 2).
- Wird der Controller während der Ablage neu gestartet, setzt er sie danach automatisch fort.

Ergebnis: *Fertig*, *Teilweise abgelegt* (mindestens ein Ziel ging nicht) oder *Fehler*.

**Erneut ablegen:** Ist eine Ablage fehlgeschlagen (z. B. NAS aus, Passwort geändert), lässt sie sich in der Job-Ansicht wiederholen – ohne neue Verarbeitung. Dabei gelten die aktuellen Speicherziele des Profils; bereits erfolgreich abgelegte Dateien werden übersprungen.

## Nebenbei

- **Live-Fortschritt:** Jeder Schritt wird über Server-Sent Events sofort in der Weboberfläche angezeigt, in der Fortschritts-Kachel und im Protokoll des Jobs.
- **Erneut verarbeiten:** Startet einen Job ab Schritt 5 neu, mit den bereits gescannten Seiten und ohne neuen Scan. Nützlich nach geänderten Profileinstellungen.
- **Debug-Paket:** Enthält Protokoll, Seitenanalyse und optional die Seitenbilder eines Jobs, zum Weitergeben an Claude.

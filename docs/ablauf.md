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
    R{{"Prüfen vor dem Ablegen?<br/><small>Option im Profil</small>"}}:::controller
    V["Prüfansicht<br/><small>Benutzer prüft und gibt frei</small>"]:::user
    G["7 · Ablegen<br/><small>Nextcloud, SMB, Paperless …</small>"]:::controller
    H["Fertig<br/><small>Seiten bearbeiten jederzeit möglich</small>"]:::user
    A --> B --> C --> D --> E --> F --> R
    R -- nein --> G
    R -- ja --> V
    V -- "freigegeben, ohne Änderung" --> G
    V -- "mit Änderungen" --> E
    G --> H
    H -- "Seiten bearbeiten → Übernehmen" --> E

    classDef agent fill:#E1F5EE,stroke:#0F6E56,color:#085041
    classDef controller fill:#EEEDFE,stroke:#534AB7,color:#3C3489
    classDef processor fill:#FAECE7,stroke:#993C1D,color:#712B13
    classDef user fill:#F1EFE8,stroke:#5F5E5A,color:#2C2C2A
```

<sub>Grün = Agent (Pi) · Lila = Controller · Orange = Processor · Grau = Weboberfläche</sub>

Bearbeitungen in der Weboberfläche ändern nie die fertigen Dateien direkt. Sie werden als Vorgaben je Seite gespeichert und wirken erst, wenn der Processor den Job ab Schritt 5 neu verarbeitet – siehe [Seiten bearbeiten](#seiten-bearbeiten).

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
| 2 | Weißabgleich | Farbstich entfernen (nur Farbe) |
| 3 | Hintergrund aufhellen | Papier reinweiß, Durchscheinen ausblenden (Farbe, Graustufen) |
| 4 | Gerade ausrichten | Schräglage bis ±20°, an den Textzeilen gemessen |
| 5 | Auf Format bringen | Zugabe wieder entfernen, exakt A4 usw. |
| 6 | S/W-Umwandlung | nur Modus „Schwarz/Weiß“: aus dem Graustufen-Scan |

Danach wird das PDF erzeugt. `ocrmypdf` dreht quer liegende oder auf dem Kopf stehende Seiten, legt die Textebene an und erzeugt PDF/A. Zum Schluss entstehen die weiteren Formate (TIFF, JPG/PNG, TXT), und Dateiname sowie Unterordner je Speicherziel werden aus den Vorlagen berechnet, z. B. `{date}_{title:.50}` – hier ist die erste Textzeile bekannt.

Alle Dateien gehen an den Controller; der Processor ist damit fertig und nimmt den nächsten Job.

## 6a. Prüfen vor dem Ablegen (optional, Controller)

Ist im Profil **„Prüfen vor dem Ablegen“** eingeschaltet, legt der Controller noch nichts ab. Der Job wartet mit den fertigen Dokumenten auf eine Freigabe in der Weboberfläche. *(Prüfen)*

- **Freigeben ohne Änderung:** Die schon erzeugten Dateien werden sofort abgelegt (weiter mit Schritt 7). Es wird nichts neu berechnet.
- **Mit Änderungen übernehmen:** Der Job wird mit den Änderungen ab Schritt 5 neu verarbeitet und danach **ohne zweite Prüfung** abgelegt.
- **Verwerfen:** Der Job wird abgebrochen, abgelegt wird nichts.

## 7. Ablegen (Controller)

Der Controller legt die Dateien selbst in jedem **Speicherziel** des Profils ab, jeweils im vorberechneten Unterordner. Die Zugangsdaten liegen verschlüsselt auf dem Controller und verlassen ihn nicht. *(Ablage)*

- Schlägt eine Übertragung fehl, versucht er es erneut (`DELIVERY_RETRIES`, Standard 3, mit wachsender Pause).
- Mehrere Jobs werden parallel abgelegt (`DELIVERY_WORKERS`, Standard 2).
- Wird der Controller während der Ablage neu gestartet, setzt er sie danach automatisch fort.

Ergebnis: *Fertig*, *Teilweise abgelegt* (mindestens ein Ziel ging nicht) oder *Fehler*.

**Erneut ablegen:** Ist eine Ablage fehlgeschlagen (z. B. NAS aus, Passwort geändert), lässt sie sich in der Job-Ansicht wiederholen – ohne neue Verarbeitung. Dabei gelten die aktuellen Speicherziele des Profils; bereits erfolgreich abgelegte Dateien werden übersprungen.

## Seiten bearbeiten

Derselbe Seiten-Editor steht an zwei Stellen zur Verfügung:

| Wann | Wo | Abschluss |
|---|---|---|
| Vor dem Ablegen | Prüfansicht (Schritt 6a), nur mit Profil-Option | „Übernehmen & ablegen“ |
| Nach dem Ablegen, bei jedem Job | Job-Ansicht → **Seiten bearbeiten** | „Übernehmen & neu verarbeiten“ |

Möglich sind: Seiten drehen, entfernen (auch als leer erkannte wieder aufnehmen), per Drag & Drop umsortieren und mit der Schere ein neues Dokument beginnen.

**Voraussetzungen:** Der Job läuft gerade nicht, und die **Rohdaten** (die gescannten Seitenbilder) sind noch vorhanden. Sie werden `RETENTION_DAYS` Tage (Standard 14) nach Abschluss des Jobs gelöscht; danach gibt es weder „Seiten bearbeiten“ noch „Neu verarbeiten“.

### Was beim Übernehmen passiert

1. **Speichern (Controller):** Je Seite werden Drehung, Position, Dokumentgrenze und behalten/entfernen gespeichert. Der Job wird neu eingereiht und als „geprüft“ markiert. *(In Warteschlange)*
2. **Leerseiten prüfen (Processor, Schritt 5):** Die Erkennung läuft erneut, aber die Entscheidung aus dem Editor hat Vorrang – eine von Hand entfernte Seite bleibt entfernt, eine wieder aufgenommene bleibt drin.
3. **Aufteilen:** Statt der automatischen Aufteilung (z. B. Trennblatt) gelten Reihenfolge und Grenzen aus dem Editor.
4. **Aufbereiten und OCR (Schritt 6):** Alle Bildschritte laufen erneut. Die Drehung aus dem Editor wird nach dem Geraderichten angewendet; die automatische Drehung von `ocrmypdf` ist dann abgeschaltet, damit sie die Vorgabe nicht überstimmt.
5. **Ablegen (Schritt 7):** Die neuen Dateien werden in **allen** Speicherzielen und der Integration abgelegt – ohne erneute Prüfung, auch wenn das Profil sie verlangt.

### Was wiederholt wird – und was nicht

| | Wiederholt? | Hinweis |
|---|---|---|
| Scannen, Hochladen | nein | Es werden die gespeicherten Rohdaten verwendet |
| Leerseiten-Erkennung | ja | Editor-Entscheidungen haben Vorrang |
| Bildaufbereitung, OCR, PDF/A, Exportformate | ja | komplett neu |
| Profileinstellungen | **aktueller Stand** | Änderungen am Profil seit dem Scan wirken mit; nur die Scan-Einstellungen (Auflösung, Farbe …) bleiben die des Scans |
| Dateiname | neu berechnet | Datum/Uhrzeit und `{seq}` bleiben die des Scans; `{title}` kann sich ändern, wenn eine andere Seite vorne steht |
| Auswahl der Integration (z. B. Paperless-Korrespondent, Tags) | nein | bleibt wie beim Scan gewählt |
| Ablage | ja, in alle Ziele | Bereits abgelegte Dateien werden **nicht** gelöscht: je nach Ziel wird die Datei ersetzt oder es entsteht eine zweite (lokales Ziel: `_2`, `_3` … angehängt); in Paperless entsteht ein weiteres Dokument |

Wurde der Job schon abgelegt, fragt die Weboberfläche deshalb vor dem Übernehmen nach.

## Nebenbei

- **Live-Fortschritt:** Jeder Schritt wird über Server-Sent Events sofort in der Weboberfläche angezeigt, in der Fortschritts-Kachel und im Protokoll des Jobs.
- **Erneut verarbeiten:** Startet einen Job ab Schritt 5 neu, mit den bereits gescannten Seiten und ohne neuen Scan. Nützlich nach geänderten Profileinstellungen. Wiederholt wird dasselbe wie beim [Seiten bearbeiten](#seiten-bearbeiten); früher gespeicherte Editor-Vorgaben gelten weiter. Anders als dort greift die Prüfung des Profils wieder – der Job wartet also erneut auf Freigabe, wenn „Prüfen vor dem Ablegen“ eingeschaltet ist.
- **Debug-Paket:** Enthält Protokoll, Seitenanalyse und optional die Seitenbilder eines Jobs, zum Weitergeben an Claude.

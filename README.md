# smart-scan

Netzwerk-Scanlösung für Dokumentenscanner (entwickelt für den **Fujitsu fi-6130**, funktioniert mit jedem SANE-Scanner) – komplett in Docker, mit Weboberfläche, Tastenbelegung, zuverlässiger Leerseitenerkennung, OCR und Ablage in Nextcloud, SMB, SFTP & Co.

```
┌──────────────────────┐        ┌───────────────────────────┐        ┌────────────────────────┐
│ Agent (Raspberry Pi) │  HTTP  │ Controller (Web-App + API)│  HTTP  │ Processor (OCR-Server) │
│ SANE · Tasten · Scan │ ─────► │ Profile · Jobs · Status   │ ◄───── │ Leerseiten · Bild · OCR│
│ Offline-Puffer       │        │ Ablage in Speicherziele   │        │ PDF und Exportformate  │
└──────────────────────┘        └─────────────┬─────────────┘        └────────────────────────┘
   1…n pro Standort                   genau 1 │                        0…n, teilen sich die Queue
                                              ▼
                              Nextcloud · SMB · SFTP · Paperless …
```

Alle drei Dienste sind eigene Container. Sie können zusammen auf einem Gerät laufen (`docker-compose.yml`) oder beliebig verteilt werden (`deploy/*`). Agents und Processoren melden sich selbst beim Controller an – es muss nur `CONTROLLER_URL` und `NODE_TOKEN` stimmen.

📖 **[Installationsanleitung](docs/anleitung.md)** – Betrieb auf einem Gerät und verteilt auf drei Geräte.
🔄 **[Ablauf eines Scans](docs/ablauf.md)** – vom Tastendruck bis zur Ablage, Schritt für Schritt.
🏠 **[Lese-API & Smart Home](docs/api.md)** – Scanner-Zustand per API-Schlüssel abfragen, mit Beispielen für openHAB und Home Assistant.
🖨️ **[SANE-Backends](docs/sane-backends.md)** – welcher Treiber für welchen Scanner (Fujitsu, Canon, Epson, HP, Netzwerkgeräte …).

## Funktionen

- **Mehrere Scanner an mehreren Raspberry Pis**: jeder Pi betreibt einen Agent, alle werden über denselben Controller verwaltet und vom selben Processor verarbeitet. Eindeutige Agent-Kennung (auch bei gleichen Hostnamen), Bezeichnung/Standort pro Agent, Scanner-Umzug auf einen anderen Pi mit einem Klick.
- **Alle Tasten nutzbar**: beim fi-6130 „Scan“ und „Send to“, jeweils kombiniert mit der Funktionsnummer am Display → z. B. Scan + 1 = S/W, Scan + 2 = Farbe, Send to + 1 = Belege … Tasten werden im Scanner-Wizard **live erkannt**, wenn man sie drückt.
- **Ein-/Aus-Status** jedes Scanners in der Oberfläche (eingeschaltet, Energiesparmodus, scannt, Papier eingelegt, ausgeschaltet/nicht verbunden, Agent offline).
- **Optional automatisch scannen**, sobald Papier eingelegt wird.
- **Profile** (per Wizard): Farbmodus, Auflösung, Papierformat/automatische Länge, Seitenmodus *nur Vorderseite / immer beidseitig / Rückseite automatisch erkennen*, Leerseiten-Empfindlichkeit, OCR-Sprachen, Begradigen, Drehen, PDF/A, Dateinamen-Vorlage, mehrere Speicherziele mit eigenem Unterordner, Aufteilen eines Stapels per Trennblatt.
- **Farbmodus automatisch**: in Farbe scannen, der Processor entscheidet je Seite – Farbe nur bei Logo, Stempel, Textmarker oder Foto, sonst Graustufen oder Schwarz/Weiß. Reine Textseiten werden so oft um 90 % und mehr kleiner.
- **Dateigröße** wählbar (*Normal / Klein / Minimal*): S/W-Seiten immer verlustfrei als JBIG2, Farb-/Graustufenseiten stärker komprimiert, bei *Minimal* auf 200 dpi verkleinert.
- **Prüfen vor dem Ablegen** (optional je Profil): Der Job wartet nach der Verarbeitung – Seiten drehen, entfernen, umsortieren oder das Dokument teilen, dann freigeben. Dieselbe Bearbeitung geht später bei jedem Job über **Seiten bearbeiten** – mit Neuverarbeitung und erneuter Ablage (Details in [docs/ablauf.md](docs/ablauf.md#seiten-bearbeiten)).
- **Leerseitenerkennung**, die Lochungen (auch 4-fach und als Ring), Randschatten, Staub und Durchscheinen ignoriert – Details unten.
- **Benutzer und Rollen** (*Benutzer* / *Admin*), Anmeldung mit Passwort, **2FA (TOTP)** mit Wiederherstellungscodes, **Passkeys** und **OIDC/Single Sign-on** (z. B. Keycloak, Admin-Rolle aus einem Claim). Jeder Benutzer hat sein eigenes Dashboard und sieht seine eigenen Scans und die Tastenscans. **Scanner-Zugriff je Benutzer** (Administration → Benutzer): alle Scanner oder nur ausgewählte – gilt für Übersicht, Profile, Jobs, Live-Updates und die API. Benutzer legen sich **eigene Speicherziele** und **eigene Profile** an, die nur sie sehen (Ablage z. B. in der eigenen Nextcloud); die Speicherziele und Profile des Admins sind gemeinsam.
- **Integrationen** pro Benutzer (per Wizard), zunächst **Paperless-ngx**: Korrespondenten, Dokumenttypen und Tags werden importiert, mit Infos zur angebundenen Instanz. **Integrationsprofile** laden mit der eigenen Verbindung hoch, liefern Dateinamen-Variablen `{correspondent}`, `{document_type}`, `{tags}` und bekommen eine Dashboard-Kachel, in der vor jedem Scan Korrespondent, Dokumenttyp und Tags gewählt (oder neu angelegt) werden – alles optional. Integrationsprofile lassen sich keiner Scannertaste zuweisen.
- **Speicherziele**: WebDAV/Nextcloud, SMB/Samba, SFTP/SSH (optional mit Befehl nach dem Upload), FTP/FTPS, E-Mail, Paperless-ngx (API), S3/MinIO, HTTP-Webhook, lokaler Ordner. Mit „Verbindung testen“, Zugangsdaten verschlüsselt gespeichert.
- **Dashboard aus Kacheln**: 1-Klick-Scanprofile (Scanner + Profil), Scanner-Status, Scan-Fortschritt, letzte Jobs, Dienste, Statistik, Tastendrücke. Im Bearbeitungsmodus per Drag & Drop anordnen (auch per Touch), Breite ändern, hinzufügen und entfernen; das Layout wird serverseitig gespeichert.
- **Für Handy optimiert**: Kopfzeile mit Bereichsmenü, Bottom-Sheets, große Touch-Ziele, Hell/Dunkel/Automatisch, als App auf den Startbildschirm legbar.
- **Fortschritt live** (Server-Sent Events): Scannen → Übertragen → Leerseiten → OCR → Ablage, mit Protokoll.
- **Seitenvorschau** mit Analyse-Overlay; Seiten manuell behalten/entfernen und **neu verarbeiten**.
- **Lese-API mit API-Schlüsseln** (je Benutzer, nur lesend): Scanner-Zustand (ein/aus, Ruhemodus, Papier, scannt), letzter Tastendruck und Jobs für openHAB, Home Assistant & Co. – siehe [docs/api.md](docs/api.md).
- **Offline-fähig**: Ist der Controller nicht erreichbar, scannt der Agent per Taste mit der zuletzt bekannten Konfiguration weiter und liefert später nach.
- Wiederholte Zustellung, Neu-Einreihen bei abgestürztem Worker, automatische Löschung der Rohdaten nach `RETENTION_DAYS`.

## Schnellstart (alles auf einem Gerät)

```bash
git clone https://github.com/andrem1987/smart-scan.git && cd smart-scan
cp .env.example .env        # NODE_TOKEN, SECRET_KEY, ADMIN_PASSWORD setzen
docker compose up -d        # zieht die Images von ghcr.io (oder: docker compose build)
```

Dann `http://<host>:8080` öffnen und:

1. **Profile → „Empfohlene Vorlagen anlegen“** (oder eigenes Profil per Wizard).
2. **Speicherziele →** z. B. Nextcloud (WebDAV-URL `https://cloud…/remote.php/dav/files/BENUTZER/`, App-Passwort) und **Verbindung testen**.
3. Im Profil unter „Ablage“ das Ziel zuordnen.
4. **Scanner → Scanner hinzufügen** → Gerät wählen → Tasten drücken und Profile zuordnen.

### Umstieg vom bisherigen scanbd-Setup

Auf dem Pi darf kein anderer Dienst den Scanner belegen:

```bash
sudo systemctl disable --now scanbd scanbm.socket saned.socket 2>/dev/null
```

## Verteilter Betrieb

| Rolle | Wo | Datei |
|---|---|---|
| Agent | Raspberry Pi mit Scanner(n) – auch 32 Bit (Pi 2) | `deploy/agent/compose.yml` |
| Processor | leistungsstarker Server (beliebig viele) | `deploy/processor/compose.yml` |
| Controller | Server/NAS, erreichbar für Browser, Agents und Processoren | `deploy/controller/compose.yml` |

Die fertigen Ausschnitte inkl. Token zeigt die Weboberfläche unter **System & Debug**. Ein Pi 4/5 schafft auch die OCR selbst – nur langsamer. Läuft kein Processor, bleiben Scans in der Warteschlange und werden verarbeitet, sobald einer verbunden ist.

Für den Zugriff von außen den Controller hinter einen Reverse-Proxy mit TLS stellen. Mit `AUTH_DISABLED=true` kann die eingebaute Anmeldung abgeschaltet werden, wenn der Proxy authentifiziert (z. B. oauth2-proxy vor Keycloak) – die Agent/Processor-API bleibt über `NODE_TOKEN` geschützt.

## Profile: global oder pro Scanner?

Ein Profil gilt entweder **für alle Scanner** (unter Profile im Bereich **Global**) oder nur für **bestimmte Scanner** (dann unter dem jeweiligen Scanner) – mit belegten Tasten, „Jetzt scannen“ und „Aufs Dashboard“. Die **Tastenbelegung** gehört dagegen zum Scanner, ebenso optionale **Geräte-Overrides** (z. B. abweichendes `df-action`). Geräteoptionen im Profil werden nur gesetzt, wenn der jeweilige Scanner sie kennt; so bleibt ein Profil auch mit einem anderen Scannermodell nutzbar.

## Leerseitenerkennung

Im Modus *Rückseite automatisch erkennen* wird immer vollständig duplex gescannt; der Processor entscheidet pro Rückseite:

1. Papierhelligkeit schätzen und Bild normalisieren – leichtes Durchscheinen verschwindet.
2. Rand (Standard 4 mm) ignorieren.
3. Zusammenhängende dunkle Flächen klassifizieren: **Lochungen** (rund, 3,5–9,5 mm, randnah; auch angeschnitten oder nur als Ring), **Randlinien/Schatten**, **Staub** → ignoriert.
4. Kennzahlen: Tintenanteil, höchste Dichte in einem 10×10-mm-Fenster, Anzahl textähnlicher Flächen. Erreicht **eine** davon ihren Schwellwert, bleibt die Seite.
5. Grenzfälle werden optional per Tesseract gegengeprüft. Im Zweifel bleibt die Seite.

Warum nicht mehr `--swskip`? Das SANE-Backend wertet eine Seite als beschrieben, sobald *ein einziger* ½-Zoll-Block über dem Schwellwert liegt. Ein schwarzes Lochungsloch füllt rund 18 % eines Blocks – bei `swskip 8` bleibt die Rückseite also immer erhalten. Außerdem blendet das Backend nur den linken und oberen Rand aus; auf der Rückseite liegen die Löcher aber rechts. Siehe [docs/fujitsu-fi-6130.md](docs/fujitsu-fi-6130.md).

Falsch erkannte Seiten in der Job-Ansicht über **Seiten bearbeiten** wieder aufnehmen oder entfernen; mit „Übernehmen“ wird der Job neu verarbeitet. Die Ansicht **Analyse** je Seite zeigt, was die Erkennung gesehen hat.

## Dateinamen und Exportformate

**Formate** (beliebig kombinierbar, pro Profil): PDF bzw. PDF/A, mehrseitiges **TIFF** (S/W mit CCITT G4), **JPG** und **PNG** pro Seite (optional als **ZIP** gebündelt) sowie **TXT** mit dem OCR-Text. Bilder werden wie im PDF begradigt und gedreht exportiert. Alle Dateien gehen an jedes Speicherziel; E-Mail verschickt sie gesammelt in einer Nachricht, Paperless erhält nur das PDF (bzw. das beste verfügbare Format).

**Dateiname** als Vorlage mit Variablen – in der Weboberfläche per Antippen einfügbar, mit Live-Vorschau. Die Endung wird automatisch angehängt.

| Gruppe | Variablen |
|---|---|
| Datum & Zeit | `{date}` `{time}` `{year}` `{month}` `{month_name}` `{day}` `{weekday}` `{kw}` `{hour}` `{minute}` `{second}` `{now:%d.%m.%Y}` (beliebiges strftime-Format) |
| Scan | `{profile}` `{scanner}` `{agent}` `{source}` `{button}` `{function}` `{color}` `{dpi}` |
| Dokument | `{title}` (erste Textzeile laut OCR) `{pages}` `{n}` `{page}` (Einzelseiten) `{seq}` (fortlaufend je Profil) `{job}` |

Formatangaben wie in Python: `{title:.30}` kürzt auf 30 Zeichen, `{seq:05d}` füllt mit Nullen auf. Beispiel: `{year}-{month}-{day}_{title:.40}` → `2026-12-11_Rechnung Nr 4711.pdf`. Dieselben Variablen funktionieren im Unterordner eines Speicherziels, z. B. `{agent}/{year}/{month}`. Existiert eine Datei bereits, wird `_2`, `_3` … angehängt.

## Ohne Scanner ausprobieren

Unter **System → Scanner-Simulator** lässt sich ein simulierter Fujitsu fi-6130 einschalten – er läuft direkt im Controller, ein Agent-Container ist nicht nötig. Er erscheint als Agent und Scanner „Simulator“ (mit Scan-Taste, bei frischer Installation samt Testprofil) und liefert realistische Testseiten: leicht schief eingezogen, mit Lochung, Rauschen und Zugabe-Streifen. Verarbeitet wird ganz normal von den Processoren.

| Testvorlage | Inhalt |
|---|---|
| Gemischter Stapel | Brief mit Farblogo und blauer Unterschrift, Rechnung mit grauer Tabelle, Seite auf dem Kopf, Fotoseite; Rückseiten leer bzw. mit Notiz |
| Zwei Dokumente mit leerem Trennblatt | zum Testen von „Stapel aufteilen“ |
| Nur Textseiten | Anzahl einstellbar (1–200), z. B. für Leistungstests |
| Leeres Blatt | Leerseitenerkennung |

Ein Agent mit `SMARTSCAN_SIMULATE=1` meldet statt echter Scanner denselben Simulator (z. B. um den Agent selbst zu testen).

## Entwicklung

```bash
# Controller
cd controller && pip install -r requirements.txt && DATA_DIR=/tmp/ss ADMIN_PASSWORD=test NODE_TOKEN=dev PYTHONPATH=../common:../agent uvicorn app.main:app --reload --port 8080
# Processor
cd processor && pip install -r requirements.txt && CONTROLLER_URL=http://localhost:8080 NODE_TOKEN=dev WORK_DIR=/tmp/work PYTHONPATH=../common:. python -m smartscan_processor.main
# Agent mit Simulator statt SANE (alternativ: System → Scanner-Simulator im Controller)
cd agent && CONTROLLER_URL=http://localhost:8080 NODE_TOKEN=dev SPOOL_DIR=/tmp/spool SMARTSCAN_SIMULATE=1 PYTHONPATH=../common:. python -m smartscan_agent.main
# Tests
PYTHONPATH=processor pytest tests/
```

API-Dokumentation: `http://<host>:8080/api/docs`.

## Umgebungsvariablen

| Variable | Dienst | Standard | Bedeutung |
|---|---|---|---|
| `NODE_TOKEN` | alle | – | gemeinsames Geheimnis für Agents/Processoren |
| `SECRET_KEY` | Controller | wird erzeugt | Sitzungen + Verschlüsselung der Zugangsdaten (nicht ändern!) |
| `ADMIN_USER` / `ADMIN_PASSWORD` | Controller | admin / wird erzeugt | erster Admin – nur beim allerersten Start, solange es keine Benutzer gibt; erzeugte Werte stehen in `/data/secrets.env`. Danach Benutzer in der Oberfläche verwalten |
| `PUBLIC_URL` | Controller | – | öffentliche Adresse hinter einem Reverse-Proxy, z. B. `https://scan.example.de` – für Passkeys und die OIDC-Rücksprungadresse |
| `AUTH_DISABLED` | Controller | false | Login abschalten (nur hinter authentifizierendem Proxy) |
| `RETENTION_DAYS` | Controller | 14 | Rohdaten-Aufbewahrung |
| `INTEGRATION_SYNC_MINUTES` | Controller | 15 | Integrationen (z. B. Paperless) im Hintergrund abgleichen, 0 = aus |
| `DELIVERY_WORKERS` | Controller | 2 | parallele Ablagen in Speicherziele |
| `DELIVERY_RETRIES` | Controller | 3 | Versuche je Datei und Ziel (mit wachsender Pause) |
| `CONTROLLER_URL` | Agent, Processor | http://controller:8080 | Adresse des Controllers |
| `AGENT_NAME` | Agent | Hostname | Anzeigename (in der Oberfläche änderbar) |
| `AGENT_ID` | Agent | wird erzeugt | feste Kennung; sonst automatisch in `spool/agent-id` |
| `BUTTON_POLL_INTERVAL` | Agent | 0.25 | Sekunden zwischen Tastenabfragen |
| `SANE_BACKENDS` | Agent | alle | nur diese SANE-Backends laden, z. B. `fujitsu,canon_dr` – siehe [Übersicht](docs/sane-backends.md) |
| `DISCOVERY_TIMEOUT` | Agent | 60 | Abbruch der Gerätesuche in Sekunden |
| `SCAN_FORMAT` | Agent | png | `tiff` spart CPU auf schwachen Pis (z. B. Pi 2), größerer Upload |
| `IGNORE_DEVICES` | Agent | – | Gerätepräfixe ignorieren, z. B. `v4l:,net:` |
| `CONTROLLER_ERROR_LOG_INTERVAL` | Agent, Processor | `300` | Ist der Controller nicht erreichbar, wird das einmal mit Ursache gemeldet und danach nur alle so viele Sekunden erinnert |
| `LOG_RETENTION_DAYS` | Controller | `30` | So viele Tage bleiben die Logs der Agents/Processoren erhalten (System → Log-Symbol) |
| `LOG_MAX_MB` | Controller | `5` | Höchstgröße des Logs je Agent/Processor; darüber fällt die ältere Hälfte weg |
| `PROCESSOR_PRIORITY_WAIT` | Controller | `15` | Sekunden, die ein Job auf einen freien, höher priorisierten Processor wartet (Reihenfolge unter **System** per Ziehen); danach nimmt ihn jeder |
| `HOST_IP` | Agent, Processor | – | IP-Adresse, die unter **System** angezeigt wird. Nur nötig, wenn der Controller das Gerät nicht unter seiner LAN-Adresse sieht (z. B. Processor im selben Docker-Netz oder hinter einem Reverse-Proxy) |
| `WORKER_NAME` | Processor | Containername | Anzeigename; ohne Angabe bekommt jeder Processor (auch bei `--scale processor=N`) automatisch einen eindeutigen Namen |
| `WORKER_CONCURRENCY` | Processor | 1 | parallele Jobs |
| `OCR_JOBS` | Processor | CPU / Concurrency | Threads pro OCR-Job |

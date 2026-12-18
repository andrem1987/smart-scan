# Installationsanleitung

smart-scan besteht aus drei Diensten. Sie können zusammen auf **einem Gerät** laufen oder auf **drei Geräte** verteilt werden:

| Dienst | Aufgabe | braucht |
|---|---|---|
| **Agent** | erkennt Scanner, fragt Tasten ab, scannt | USB-Zugriff auf den Scanner |
| **Processor** | Leerseiten, Bildaufbereitung, OCR, PDF | CPU (OCR ist rechenintensiv) |
| **Controller** | Weboberfläche, Profile, Warteschlange, **Ablage in Speicherziele** | wenig Ressourcen, Speicher für Rohdaten, Netzwerkzugriff auf die Speicherziele |

Agent und Processor bauen die Verbindung **zum Controller** auf (HTTP, Port 8080). Der Controller muss die anderen Geräte nicht erreichen können – wohl aber die Speicherziele (Nextcloud, NAS, SFTP …). Die Zugangsdaten der Ziele verlassen den Controller nicht.

- [Teil A – Alles auf einem Gerät](#teil-a--alles-auf-einem-gerät)
- [Teil B – Verteilt auf drei Geräte](#teil-b--verteilt-auf-drei-geräte)
- [Ersteinrichtung in der Weboberfläche](#ersteinrichtung-in-der-weboberfläche) (für beide Varianten)
- [Benutzer, Anmeldung und Integrationen](#benutzer-anmeldung-und-integrationen) (2FA, Passkeys, Keycloak, Paperless)
- [Updates, Backup, Fehlersuche](#updates-backup-fehlersuche)

---

## Teil A – Alles auf einem Gerät

Typisch: ein Raspberry Pi 4 oder 5 (mind. 4 GB RAM), an dem der Scanner hängt. OCR läuft dann ebenfalls auf dem Pi – ein beidseitiges A4-Blatt dauert dort einige Sekunden länger als auf einem Server, funktioniert aber zuverlässig.

### A1. System vorbereiten

1. **Raspberry Pi OS Lite (64-Bit)** installieren (Raspberry Pi Imager; SSH aktivieren).
2. Docker installieren:
   ```bash
   curl -fsSL https://get.docker.com | sudo sh
   sudo usermod -aG docker $USER      # danach einmal ab- und wieder anmelden
   ```
3. **Alte Scan-Dienste abschalten** – sonst ist der Scanner belegt (betrifft das bisherige scanbd-Setup):
   ```bash
   sudo systemctl disable --now scanbd scanbm.socket saned.socket 2>/dev/null
   ```
4. Scanner einschalten und prüfen, ob er per USB erkannt wird:
   ```bash
   lsusb | grep -i fujitsu       # z. B. „Fujitsu, Ltd fi-6130dj“
   ```

### A2. smart-scan installieren

```bash
git clone https://github.com/andrem1987/smart-scan.git
cd smart-scan
cp .env.example .env
```

In `.env` drei Werte setzen (Zufallswerte erzeugen mit `openssl rand -base64 32`):

```ini
NODE_TOKEN=<zufälliger Wert>
SECRET_KEY=<anderer zufälliger Wert>     # später nicht mehr ändern!
ADMIN_PASSWORD=<Passwort für die Weboberfläche>
```

### A3. Starten

```bash
docker compose up -d
docker compose ps          # alle drei Dienste „running“?
docker compose logs -f agent
```

Im Agent-Log sollte nach wenigen Sekunden stehen:

```
Neues Gerät: fujitsu:fi-6130dj:12345 (FUJITSU fi-6130dj)
fujitsu:fi-6130dj:12345 geöffnet – Tasten: ['email', 'scan']
```

> **Images:** `docker compose up` lädt fertige Images von `ghcr.io/andrem1987/…`. Sind die Pakete auf GitHub privat, vorher `docker login ghcr.io` (Benutzer + Personal Access Token mit `read:packages`) ausführen – oder die Images lokal bauen: `docker compose build` (auf dem Pi dauert das beim Processor 10–20 Minuten).

### A4. Weboberfläche öffnen

`http://<IP-des-Pi>:8080` – Anmeldung mit `admin` und dem `ADMIN_PASSWORD` aus `.env`. Weiter mit der [Ersteinrichtung](#ersteinrichtung-in-der-weboberfläche).

### A5. Speicherziel „Lokaler Ordner“ (optional)

Der Ordner `./data/output` ist im Controller als `/output` eingebunden (die Ablage übernimmt der Controller). Ein Speicherziel vom Typ „Lokaler Ordner“ mit Basisordner `/output` legt die PDFs dort ab – praktisch z. B. für einen per NFS/SMB gemounteten NAS-Ordner.

---

## Teil B – Verteilt auf drei Geräte

Beispiel-Aufteilung:

| Gerät | Rolle | Beispiel | Adresse im Beispiel |
|---|---|---|---|
| 1 | **Controller** (Weboberfläche) | Docker-Server / NAS / Proxmox-VM | `scan.example.lan` bzw. `192.168.1.10` |
| 2 | **Processor** (OCR) | leistungsstarker Server | `192.168.1.20` |
| 3 | **Agent** (Scanner) | Raspberry Pi mit fi-6130 | `192.168.1.30` |

Reihenfolge: **erst Controller, dann Processor, dann Agent.** Auf allen drei Geräten muss Docker installiert sein (`curl -fsSL https://get.docker.com | sudo sh`).

Auf jedem Gerät wird das Repository geklont, aber nur die jeweilige Compose-Datei aus `deploy/` gestartet:

```bash
git clone https://github.com/andrem1987/smart-scan.git && cd smart-scan
```

### B1. Gerät 1 – Controller

```bash
cd deploy/controller
nano compose.yml
```

Werte setzen:

```yaml
NODE_TOKEN: <zufälliger Wert>          # muss auf allen Geräten gleich sein
SECRET_KEY: <anderer zufälliger Wert>  # nie mehr ändern
ADMIN_PASSWORD: <Passwort>
```

Starten und prüfen:

```bash
docker compose up -d
curl http://localhost:8080/healthz     # → {"ok":true}
```

Port 8080 muss von Gerät 2 und 3 aus erreichbar sein (Firewall!). Test von dort: `curl http://192.168.1.10:8080/healthz`.

Der Controller legt die fertigen Dateien in den Speicherzielen ab – er braucht also Netzwerkzugriff auf Nextcloud, NAS usw. Das Ziel „Lokaler Ordner“ bezieht sich auf `./output` auf **diesem** Gerät.

#### Optional: Reverse-Proxy mit HTTPS

Für den Zugriff von außen oder mit eigenem Hostnamen den Controller hinter einen Reverse-Proxy stellen. Wichtig: Die Live-Anzeige nutzt Server-Sent Events – **Pufferung abschalten**.

**Traefik** (v3, Docker-Labels)

Im `compose.yml` des Controllers statt `ports:` die Labels setzen und den Container in das Netz von Traefik hängen:

```yaml
services:
  controller:
    image: ghcr.io/andrem1987/smart-scan-controller:latest
    restart: unless-stopped
    # ports: ["8080:8080"]   # nicht nötig, wenn alles über Traefik läuft
    env_file: .env
    volumes:
      - ./data:/data
    networks: [proxy]
    labels:
      traefik.enable: "true"
      traefik.docker.network: proxy
      traefik.http.routers.smartscan.rule: Host(`scan.example.de`)
      traefik.http.routers.smartscan.entrypoints: websecure
      traefik.http.routers.smartscan.tls.certresolver: le
      traefik.http.services.smartscan.loadbalancer.server.port: "8080"

networks:
  proxy:
    external: true            # Netz, in dem Traefik läuft
```

`websecure` (Entrypoint auf :443) und `le` (Zertifikats-Resolver, z. B. Let's Encrypt) heißen in deiner Traefik-Konfiguration ggf. anders. Die Live-Anzeige (Server-Sent Events) funktioniert ohne weitere Einstellung, Traefik puffert nicht.

Traefik leitet erst an den Controller weiter, wenn sein Docker-Healthcheck „healthy“ meldet. Das Image prüft dafür in der ersten Minute alle 2 s (`--start-interval`, ab Docker Engine 25). Bei älteren Docker-Versionen dauert es bis zur ersten Prüfung bis zu 30 s – dann im `compose.yml` z. B. `healthcheck: { interval: 5s }` setzen.

Wichtig bei Traefik v3: Der Entrypoint bricht Anfragen standardmäßig nach 60 s ab. Damit große Uploads der Agents nicht abreißen, in der statischen Konfiguration erhöhen:

```yaml
# traefik.yml
entryPoints:
  websecure:
    address: ":443"
    transport:
      respondingTimeouts:
        readTimeout: 300s
```

Optional nur aus dem Heimnetz erreichbar machen (Middleware `ipAllowList`):

```yaml
      traefik.http.middlewares.smartscan-lan.ipallowlist.sourcerange: 192.168.0.0/16,10.0.0.0/8
      traefik.http.routers.smartscan.middlewares: smartscan-lan
```

**Caddy**
```
scan.example.de {
    reverse_proxy 192.168.1.10:8080 {
        flush_interval -1
    }
}
```

**nginx**
```nginx
location / {
    proxy_pass http://192.168.1.10:8080;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_buffering off;              # für /api/events (Live-Fortschritt)
    proxy_read_timeout 1h;
    client_max_body_size 200m;        # Seiten-Uploads der Agents
}
```

Agents und Processoren können dann statt `http://192.168.1.10:8080` auch `https://scan.example.de` verwenden.

Hinter dem Proxy zusätzlich `PUBLIC_URL: https://scan.example.de` beim Controller setzen. Passkeys funktionieren nur über HTTPS (oder `localhost`) und sind an diesen Hostnamen gebunden; auch die OIDC-Rücksprungadresse wird daraus gebildet.

Mit `AUTH_DISABLED: "true"` lässt sich die eingebaute Anmeldung abschalten, wenn der Proxy selbst authentifiziert (z. B. oauth2-proxy vor Keycloak). Die Schnittstellen für Agent und Processor bleiben über `NODE_TOKEN` geschützt.

### B2. Gerät 2 – Processor

```bash
cd deploy/processor
nano compose.yml
```

```yaml
CONTROLLER_URL: http://192.168.1.10:8080
NODE_TOKEN: <derselbe Wert wie beim Controller>
WORKER_NAME: ocr-server       # optional, Standard: Containername
WORKER_CONCURRENCY: 2        # parallele Jobs, z. B. CPU-Kerne / 2
```

```bash
docker compose up -d
docker compose logs -f
# → „smart-scan Processor … startet: ocr-server, 2 parallel …“
```

In der Weboberfläche unter **System** erscheint der Processor jetzt als „online“.

Hinweise:
- Der Processor braucht nur den Controller – Speicherziele spricht ausschließlich der Controller an, Zugangsdaten bekommt der Processor nicht.
- Es dürfen beliebig viele Processoren laufen (z. B. einer auf dem Pi als Reserve und einer auf dem Server) – sie teilen sich die Warteschlange. Jeder Job geht an genau einen freien Processor; fällt einer mitten im Job aus, wird der Job nach `STALE_PROCESSING_MINUTES` (Standard 30) neu eingereiht.
- Mehrere Processoren auf demselben Rechner: `docker compose up -d --scale processor=2`. Ohne `WORKER_NAME` heißen sie automatisch nach ihrem Container (`…-processor-1`, `…-processor-2`) und erscheinen unter **System** einzeln. Bei `--scale` daher keinen festen `WORKER_NAME` setzen.
- Priorität: Unter **System → Processoren** die Reihenfolge per Griff ziehen. Ein neuer Job geht an den obersten freien Processor (z. B. Server vor dem Pi als Reserve). Ist dieser offline oder belegt, oder holt er den Job nicht innerhalb von `PROCESSOR_PRIORITY_WAIT` Sekunden (Standard 15) ab, übernimmt der nächste.
- **Performance-Test**: Unter **System → Processoren → Performance-Test** verarbeitet jeder ausgewählte Processor künstliche Test-Dokumente mit den Einstellungen eines Profils (ohne Ablage). Das Ergebnis zeigt je Processor Dokumente pro Minute für mehrere Kombinationen aus `WORKER_CONCURRENCY` × `OCR_JOBS`, eine Empfehlung zum Kopieren in die compose.yml und – bei mehreren Processoren – eine empfohlene Priorität, die sich mit einem Klick übernehmen lässt.
- Log: Unter **System → Processoren** zeigt das Terminal-Symbol das Log des jeweiligen Processors (gespeichert im Controller unter `/data/logs`, standardmäßig 30 Tage bzw. max. 5 MB je Gerät – `LOG_RETENTION_DAYS`, `LOG_MAX_MB`). Dasselbe gibt es für jeden Agent.
- **Details und Systeminfos:** Ein Klick auf einen Agent oder Processor unter **System** öffnet ein Detailfenster mit den Reitern *Übersicht* (CPU, Arbeitsspeicher, Temperatur beim Raspberry Pi, freier Platz, IP-Adresse), *System* (Gerät, CPU, Kernel, Last, Drosselung beim Pi), *Software* (Versionen, beim Processor auch OCR-Sprachen und Einstellungen) sowie *Scanner* (Agent) bzw. *Statistik* (Processor). Agent und Processor melden diese Werte jede Minute; die IP-Adresse steht auch direkt in der Zeile.
- **IP-Adresse:** Angezeigt wird die Adresse, unter der der Controller das Gerät sieht. Läuft ein Processor im selben Docker-Netz wie der Controller, steht dort „Docker-intern“. Mit `HOST_IP` in der compose.yml lässt sich die gewünschte Adresse fest vorgeben.
- Weitere OCR-Sprachen: Image selbst bauen mit `docker build -f processor/Dockerfile --build-arg EXTRA_LANGS="fra ita" -t smart-scan-processor .`

### B3. Gerät 3 – Agent am Raspberry Pi

Vorbereitung wie in [A1](#a1-system-vorbereiten) (Docker, **scanbd abschalten**, `lsusb` prüfen). Dann:

```bash
cd deploy/agent
nano compose.yml
```

```yaml
CONTROLLER_URL: http://192.168.1.10:8080
NODE_TOKEN: <derselbe Wert wie beim Controller>
AGENT_NAME: buero-pi           # eindeutiger Name pro Agent
```

```bash
docker compose up -d
docker compose logs -f
```

Im Log muss der Scanner erscheinen (siehe A3). In der Weboberfläche unter **System** ist der Agent nun „online“ und listet das Gerät.

Der Agent puffert Scans in `./spool`. Ist der Controller kurz nicht erreichbar, funktionieren die Tasten mit der zuletzt bekannten Belegung weiter; die Scans werden nachgeliefert.

> Den fertigen Compose-Ausschnitt inklusive Token zeigt die Weboberfläche auch unter **System & Debug** an.

### B4. Weitere Scanner und weitere Raspberry Pis

**Mehrere Scanner an einem Pi:** einfach anstecken – der Agent erkennt alle automatisch, jeder wird in der Weboberfläche als eigener Scanner eingerichtet.

**Scanner an verschiedenen Raspberry Pis** (z. B. einer im Büro, einer im Keller), alle über **denselben Controller** verwaltet und vom **selben Processor** verarbeitet:

```
 Pi „Büro“   ── Agent ─┐
                       ├──►  Controller  ◄──  Processor
 Pi „Keller“ ── Agent ─┘
```

1. Auf **jedem** Pi Schritt [B3](#b3-gerät-3--agent-am-raspberry-pi) wiederholen – mit derselben `CONTROLLER_URL` und demselben `NODE_TOKEN`.
2. `AGENT_NAME` pro Pi unterschiedlich wählen (z. B. `buero-pi`, `keller-pi`). Das ist nur der Anzeigename – auch wenn zwei Pis versehentlich gleich heißen (z. B. beide Hostname `raspberrypi`), verwechselt smart-scan sie nicht: Jeder Agent erzeugt beim ersten Start eine eindeutige Kennung und speichert sie in `./spool/agent-id`. Die Weboberfläche weist auf doppelte Namen hin.
3. In der Weboberfläche unter **Scanner** erscheint jeder Pi als eigene Gruppe. Über den Stift lässt sich eine Bezeichnung vergeben (z. B. „Büro“, „Keller“); neu gefundene Geräte stehen direkt darunter mit „Einrichten“.
4. Profile gelten für alle Scanner (oder gezielt für einzelne). Die Tastenbelegung wird pro Scanner festgelegt – die Tasten am Keller-Scanner können also andere Profile starten als die im Büro.

Alle Jobs landen in derselben Warteschlange; der Processor arbeitet sie nacheinander ab bzw. mit `WORKER_CONCURRENCY: 2` parallel. Bei viel Betrieb einfach einen zweiten Processor starten.

**Scanner an einen anderen Pi umstecken:** Sobald der Scanner am neuen Pi erkannt wird, zeigt die Weboberfläche beim Scanner „Jetzt an Agent … angeschlossen“ mit dem Knopf **Dorthin umziehen**. Name, Tastenbelegung und Profile bleiben erhalten. Alternativ: Scanner bearbeiten → „Anderes Gerät / anderen Agent wählen …“.

> Wichtig: Das Volume `./spool` beim Neuaufsetzen eines Pis behalten (oder `AGENT_ID` fest setzen). Sonst meldet sich der Pi als neuer Agent und die Scanner müssen wie oben beschrieben umgezogen werden.

### B4a. Scanner anderer Hersteller (z. B. Canon) am selben Pi

smart-scan arbeitet mit jedem Scanner, den SANE unterstützt. Ein zusätzlicher Canon wird einfach per USB angesteckt; der Agent erkennt ihn neben dem Fujitsu, und er wird in der Weboberfläche wie jeder andere Scanner eingerichtet (eigene Tastenbelegung, gemeinsame Profile).

1. **Backend herausfinden.** Ist `SANE_BACKENDS` gesetzt, lädt der Agent nur diese Backends – ein Canon wäre dann unsichtbar. Einmal mit allen Backends suchen:
   ```bash
   docker compose exec agent sh -c 'cp /etc/sane.d/dll.conf.orig /etc/sane.d/dll.conf 2>/dev/null; scanimage -L'
   ```
   Der Teil vor dem ersten Doppelpunkt ist das Backend, z. B.
   `device 'canon_dr:libusb:001:007' is a CANON DR-C225 sheetfed scanner` → **canon_dr**.

   Übliche Canon-Backends: `canon_dr` (Dokumentenscanner imageFORMULA DR-…), `pixma` (PIXMA/MAXIFY-Multifunktionsgeräte), `genesys` (viele CanoScan LiDE), `canon_lide70`, `plustek`.
   Alle Backends mit Erklärung: **[docs/sane-backends.md](sane-backends.md)**. Ob ein bestimmtes Modell unterstützt wird, steht unter <http://www.sane-project.org/sane-supported-devices.html>.

2. **Backends eintragen** (Komma-getrennt) und den Agent neu starten:
   ```yaml
   SANE_BACKENDS: fujitsu,canon_dr
   ```
   ```bash
   docker compose up -d agent && docker compose logs -f agent    # → „Neues Gerät: canon_dr:…“
   ```

3. **In der Weboberfläche einrichten:** Scanner → der Canon erscheint unter dem Pi als „Neu gefunden“ → Einrichten. Im Wizard zeigt Schritt 2 die Tasten/Sensoren, die das Canon-Backend meldet; Tasten werden wie beim Fujitsu per Druck erkannt. (Nicht jedes Backend meldet Tasten – dann per Weboberfläche, Dashboard-Kachel oder „Scannen beim Einlegen“ scannen, falls ein Papiersensor vorhanden ist.)

4. **Profile:** Profile gelten für beide Scanner. Fujitsu-spezifische Geräteoptionen (z. B. `prepick`, `buffermode`) werden beim Canon automatisch übersprungen. Canon-eigene Optionen setzt du im Scanner-Wizard unter „Geräte-Optionen“ nur für den Canon (Schritt 4); die verfügbaren Namen und Werte listet Schritt 2.

**Gerätenamen nach USB-Port:** Anders als der Fujitsu (Name mit Seriennummer) benennen viele Canon-Backends das Gerät nach dem USB-Anschluss, z. B. `canon_dr:libusb:001:007`. Nach Umstecken oder Neustart ändert sich die Nummer. smart-scan ordnet den Scanner dann automatisch neu zu, wenn am selben Pi genau ein noch nicht eingerichtetes Gerät desselben Backends und Modells auftaucht. Bei **zwei identischen** Canon-Modellen an einem Pi geht das nicht eindeutig – dann nach dem Umstecken unter Scanner → Bearbeiten → „Anderes Gerät / anderen Agent wählen …“ zuordnen.

**Netzwerkscanner** (eSCL/AirScan, z. B. neuere Canon-Multifunktionsgeräte im LAN) brauchen das Paket `sane-airscan`: Agent-Image mit `docker build -f agent/Dockerfile --build-arg EXTRA_PACKAGES="sane-airscan" -t smart-scan-agent .` bauen und `airscan` in `SANE_BACKENDS` aufnehmen.

### B5. Raspberry Pi 2 und andere 32-Bit-Geräte

Ein Raspberry Pi 2 (ARMv7, 32 Bit, 1 GB RAM) eignet sich gut als **Agent** am Scanner – Controller und Processor laufen dann auf einem anderen Gerät (Teil B). Das Agent-Image wird zusätzlich für `linux/arm/v7` gebaut; es braucht nur SANE und Python aus Debian und kommt mit wenig Speicher aus.

| Dienst | Raspberry Pi 2 (32 Bit) |
|---|---|
| Agent | ✓ unterstützt |
| Controller | ✗ nur 64 Bit (amd64/arm64) |
| Processor | ✗ nur 64 Bit – OCR wäre auf dem Pi 2 ohnehin sehr langsam |

**Docker installieren:** Docker liefert für 32-Bit-Raspberry-Pi-OS ab Engine v29 keine Pakete mehr. Für ARMv7 werden stattdessen die Debian-`armhf`-Pakete verwendet:

```bash
sudo apt-get update && sudo apt-get install -y ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
echo "deb [arch=armhf signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian $(. /etc/os-release && echo $VERSION_CODENAME) stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list
sudo apt-get update && sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
sudo usermod -aG docker $USER
```

**Agent einrichten** wie in [B3](#b3-gerät-3--agent-am-raspberry-pi), mit einer zusätzlichen Einstellung in `deploy/agent/compose.yml`:

```yaml
SCAN_FORMAT: tiff      # unkomprimiert übertragen – spart die PNG-Komprimierung auf der schwachen CPU
```

Mit `tiff` muss der Pi die Seiten nicht komprimieren und hält mit dem Einzug des fi-6130 Schritt; dafür ist der Upload größer (Graustufen-A4 bei 300 dpi ≈ 9 MB pro Seite). Im kabelgebundenen Netz ist das kein Problem. Steht der Pi im WLAN, kann `png` (Standard) die bessere Wahl sein. Lokal bauen lässt sich das 32-Bit-Image mit `docker build -f agent/Dockerfile -t ghcr.io/andrem1987/smart-scan-agent:latest .` direkt auf dem Pi.

---

## Ersteinrichtung in der Weboberfläche

1. **Profile** → *Vorlagen*: legt die empfohlenen Profile an (S/W, Farbe, Graustufen, Trennblatt-Stapel, Belege, nur Vorderseite).
   Die Vorlagen funktionieren mit jedem Scanner: Optionen, die ein Gerät nicht kennt (z. B. die Fujitsu-Optionen `prepick`, `buffermode`, `df-action`), werden beim Scan übersprungen und im Job als Hinweis angezeigt. Fehlt ein Farbmodus (z. B. Lineart), scannt der Agent ersatzweise in Graustufen bzw. Farbe, und der Processor macht daraus das gewünschte Ergebnis. Auflösung, Duplex und Papierlänge werden auf das begrenzt, was das Gerät kann.
2. **Speicherziele** → *+ Ziel*, z. B. Nextcloud:
   - Typ *WebDAV*, URL `https://cloud.example.de/remote.php/dav/files/BENUTZER/`
   - Benutzer + **App-Passwort** (Nextcloud → Einstellungen → Sicherheit)
   - Basisordner z. B. `Scans` → **Testen** → Speichern
3. **Profile** → Profil antippen → Schritt *Ablage* → Ziel hinzufügen, Unterordner z. B. `{year}/{month}` → Speichern.
4. **Scanner** → *+ Scanner* → Gerät wählen → Name vergeben → **Tasten belegen**: Funktionsnummer am Scanner-Display wählen, Taste drücken, Profil zuordnen. Wiederholen für alle gewünschten Kombinationen (z. B. Scan + 1 = S/W, Scan + 2 = Farbe, Send to + 1 = Belege).
5. **Übersicht** → *Bearbeiten*: Kacheln hinzufügen (z. B. 1-Klick-Scanprofile), per Drag & Drop anordnen, Breite einstellen → *Fertig*. Profile lassen sich auch direkt in der Profilliste mit dem Pin-Symbol aufs Dashboard legen.
6. **Testscan:** Blatt einlegen, Taste drücken oder Kachel antippen. Unter **Jobs** den Fortschritt verfolgen und das Ergebnis prüfen.

Auf dem Handy lässt sich die Weboberfläche über „Zum Startbildschirm hinzufügen“ wie eine App nutzen.

---

### Farbmodus automatisch und Dateigröße

Im Profil-Wizard unter *Scannen* gibt es den Farbmodus **Automatisch (je Seite)** (Vorlage „Automatisch (kleinste Datei)“). Der Scanner scannt in Farbe; der Processor prüft jede Seite nach Weißabgleich und Hintergrundaufhellung:

- **Farbe**, wenn nennenswerte farbige Flächen da sind – Logo, Stempel, Textmarker, Foto, auch eine Unterschrift in blauer Tinte. Farbsäume an schwarzer Schrift zählen nicht.
- **Graustufen**, wenn größere Flächen mit Mitteltönen vorkommen – S/W-Foto, graue Hinterlegung, Bleistift. Abschaltbar unter *Bild* → *Graustufen zulassen*; dann gibt es nur Farbe oder S/W.
- sonst **Schwarz/Weiß** – reine Textseiten, die dann als JBIG2 nur noch einen Bruchteil groß sind.

Im Job-Protokoll steht, wie entschieden wurde, z. B. „Farbmodus automatisch – S. 1 Farbe, S. 2–4 S/W“.

Unter *OCR & Formate* → **Dateigröße**:

| Stufe | Wirkung |
|---|---|
| Normal | verlustfrei optimiert, S/W als JBIG2; Optimierung und JPEG-Qualität wie eingestellt |
| Klein | Farb-/Graustufenseiten mit JPEG-Qualität 65 und Quantisierung – am Bildschirm kaum ein Unterschied |
| Minimal | zusätzlich Farb-/Graustufenseiten auf 200 dpi, JPEG-Qualität 50 – für Archiv und Mailversand |

S/W-Seiten bleiben in jeder Stufe verlustfrei – bewusst ohne „verlustbehaftetes JBIG2“, das ähnlich aussehende Ziffern vertauschen kann.

### Prüfen vor dem Ablegen

Im Profil-Wizard unter *OCR & Formate* → *Ablauf* → **Vor dem Ablegen prüfen**. Nach der Verarbeitung wartet der Job dann mit dem Status *Wartet auf Prüfung* (auch in der Kachel *Scan-Fortschritt* sichtbar). In der Job-Ansicht:

- **Umsortieren** per Drag & Drop (auf dem Handy die Seite kurz gedrückt halten, dann ziehen),
- **Drehen** (↺ ↻) und **Entfernen** (Papierkorb),
- **Schere**: ab dieser Seite beginnt ein neues Dokument; erneut antippen führt wieder zusammen,
- **Entfernte Seiten** – auch die als leer erkannten – stehen eingeklappt unter der Liste und lassen sich mit *Wieder aufnehmen* zurückholen (falls die Leerseitenerkennung danebenlag).

**Freigeben & ablegen** legt ohne Änderungen sofort ab. Mit Änderungen heißt der Knopf **Übernehmen & ablegen**: Der Job wird mit den Änderungen neu verarbeitet und danach ohne zweite Prüfung abgelegt. Von Hand gedrehte Seiten werden dabei nicht mehr automatisch gedreht. **Verwerfen** bricht den Job ab, es wird nichts abgelegt.

Das funktioniert auch für Tastenscans – prüfen kann dann jeder, der den Job sieht.

### Ohne Scanner testen: Scanner-Simulator

*System* → **Scanner-Simulator** einschalten (nur Admins). Nach wenigen Sekunden gibt es den Agent und den Scanner „Simulator“; bei einer frischen Installation zusätzlich das Profil „Simulator-Test“ auf der Scan-Taste. Damit lassen sich Profile, Kacheln, Tastenscans, Prüfen vor dem Ablegen, Speicherziele und Integrationen durchspielen. Die **Testvorlage** bestimmt, welcher Stapel „im Einzug liegt“; **Scan-Taste drücken** löst einen Tastenscan aus. Abschalten stoppt den Simulator und blendet Agent und Scanner „Simulator“ samt Kacheln aus – Einstellungen, Tastenbelegung und Kacheln bleiben gespeichert und sind beim Wiedereinschalten zurück. Wer sie nicht mehr braucht, löscht bei ausgeschaltetem Simulator über **Scanner „Simulator“ samt Kacheln löschen** den Scanner, seine Kacheln auf allen Übersichten und seine Profil-Freigaben. Der Agent bleibt dabei nur ausgeblendet. Jobs bleiben in jedem Fall erhalten.

## Benutzer, Anmeldung und Integrationen

### Benutzer und Rollen

Beim allerersten Start legt der Controller den Admin aus `ADMIN_USER`/`ADMIN_PASSWORD` an. Alle weiteren Konten verwaltet ein Admin über das **Benutzermenü** (Avatar oben rechts) → **Administration** → *Benutzer*.

| | Benutzer | Admin |
|---|---|---|
| Scannen (Kacheln), eigenes Dashboard | ✓ | ✓ |
| Jobs | eigene + Tastenscans | alle |
| Standardprofile | nutzen | anlegen, ändern |
| Integrationen und Integrationsprofile | eigene | eigene |
| Scanner, Speicherziele, System, Benutzer | – | ✓ |

Unter **Mein Konto** ändert jeder Benutzer Anzeigename und Passwort, richtet die Zwei-Faktor-Anmeldung ein und verwaltet seine Passkeys.

### Zwei-Faktor-Anmeldung und Passkeys

- **2FA (TOTP):** *Mein Konto* → *Einrichten* → QR-Code mit einer Authenticator-App scannen (z. B. Aegis, 2FAS, Google Authenticator) → Code eingeben. Die 8 Wiederherstellungscodes sicher aufbewahren – jeder funktioniert einmal statt eines Codes. Unter *Administration* → *Anmeldung* lässt sich 2FA für alle Passwort-Konten verlangen; ein Admin kann 2FA eines Benutzers zurücksetzen.
- **Passkeys:** *Mein Konto* → *Passkey hinzufügen*. Danach auf der Anmeldeseite *Mit Passkey anmelden* – ohne Benutzername und Passwort. Voraussetzung ist HTTPS und `PUBLIC_URL` (siehe [Reverse-Proxy](#b1-gerät-1--controller)).

### Single Sign-on mit Keycloak (OIDC)

In Keycloak (Realm z. B. `home`):

1. *Clients* → *Create client* → OpenID Connect, Client-ID `smartscan`.
2. *Client authentication* **an** (vertraulicher Client), *Standard flow* an.
3. *Valid redirect URIs*: `https://scan.example.de/api/auth/oidc/callback` (steht in smart-scan zum Kopieren bereit).
4. Reiter *Credentials* → Client-Secret kopieren.
5. Für Admins: im Client unter *Roles* die Rolle `smartscan-admin` anlegen und den gewünschten Benutzern bzw. Gruppen zuweisen.

In smart-scan → *Administration* → *Anmeldung* → *OIDC / Single Sign-on*:

| Feld | Wert |
|---|---|
| Issuer-URL | `https://keycloak.example.de/realms/home` → *Issuer prüfen* |
| Client-ID / Client-Secret | `smartscan` / aus Keycloak |
| Benutzername aus Claim | `preferred_username` |
| Admin: Claim / Wert | `resource_access.smartscan.roles` / `smartscan-admin` – bei jeder Anmeldung wird die Rolle danach gesetzt. Feld leer lassen, um Rollen in smart-scan zu pflegen |
| Konten automatisch anlegen | an: unbekannte Benutzer bekommen beim ersten Login ein Konto |

Auf der Anmeldeseite erscheint dann *Anmelden mit Keycloak*. Die Anmeldung mit Passwort lässt sich abschalten; Admins können sich als Notzugang immer mit Passwort anmelden.

### Integrationen (Paperless-ngx)

Integrationen gehören dem jeweiligen Benutzer – mehrere sind möglich, z. B. zwei Paperless-Instanzen oder zwei Konten mit unterschiedlichen API-Tokens.

1. App-Menü → **Integrationen** → *+ Integration* → *Paperless-ngx*.
2. Adresse (`https://paperless.example.de`) und **API-Token** eingeben (Paperless → Profil → *API-Auth-Token*). Der Wizard prüft die Verbindung und zeigt Version, Benutzer und die gefundenen Objekte.
3. Nach dem Speichern zeigt die Integration die importierten Korrespondenten, Dokumenttypen und Tags. *Abgleichen* (Pfeil-Symbol) lädt sie neu; über *Neu* lassen sich Objekte direkt in Paperless anlegen.
   Abgeglichen wird automatisch alle 15 Minuten im Hintergrund (`INTEGRATION_SYNC_MINUTES`, 0 = aus) und beim Öffnen der Übersicht, wenn der letzte Abgleich älter als 5 Minuten ist. In Paperless neu angelegte Korrespondenten, Dokumenttypen und Tags erscheinen so ohne Zutun in der Kachel.

**Integrationsprofil:** *Profile* → *+ Profil* → im ersten Schritt **Integration** wählen und die gewünschte Integration auswählen. Ein Integrationsprofil braucht keine Speicherziele – es lädt mit der Verbindung der Integration hoch. Im Dateinamen stehen zusätzlich `{correspondent}`, `{document_type}` und `{tags}` zur Verfügung; im letzten Schritt lassen sich Vorgaben für Korrespondent, Dokumenttyp und Tags setzen.

**Kachel:** Integrationsprofil anpinnen (oder *Übersicht* → *Bearbeiten* → Kachel *Integration*). Ein Tippen auf Korrespondent, Dokumenttyp oder Tags öffnet eine Liste mit Live-Suche – oben die zuletzt verwendeten, danach nach Anzahl der Dokumente sortiert. Gibt es den Suchbegriff noch nicht, lässt er sich direkt in Paperless anlegen. Tags werden angehakt (mehrere möglich), ein Tippen auf einen Tag-Chip in der Kachel entfernt ihn. Alles ist optional; ein Tippen auf den farbigen Kopf der Kachel startet den Scan, *Auswahl zurücksetzen* stellt die Profilvorgaben wieder her.

Integrationsprofile lassen sich bewusst **keiner Scannertaste** zuweisen, weil die Taste nicht weiß, welcher Benutzer scannt. Für Tastenscans nach Paperless weiterhin das Speicherziel *Paperless-ngx* in einem Standardprofil verwenden.

---

## Updates, Backup, Fehlersuche

### Updates

```bash
git pull
docker compose pull && docker compose up -d     # bzw. im jeweiligen deploy/-Ordner
```

Bei verteiltem Betrieb zuerst den Controller aktualisieren, dann Processor und Agents.

### Backup

Alles Wichtige liegt im Datenordner des Controllers (`./data/controller` bzw. `deploy/controller/data`):

- `smartscan.db` – Scanner, Profile, Speicherziele, Jobs, Dashboard
- `secrets.env` – automatisch erzeugte Schlüssel (falls nicht in `.env` gesetzt)
- `jobs/` – Rohdaten und PDFs (werden nach `RETENTION_DAYS` automatisch gelöscht)

Zugangsdaten der Speicherziele sind mit `SECRET_KEY` verschlüsselt – den Schlüssel deshalb mitsichern.

### Fehlersuche

| Problem | Lösung |
|---|---|
| Agent-Log endet nach „SANE initialisiert“ ohne „Neues Gerät“ | Gerätesuche hing an einem Netzwerk-Backend (behoben ab Version mit `scanimage`-Suche). Zusätzlich `SANE_BACKENDS: fujitsu` setzen. |
| Scanner erscheint nicht im Agent | `lsusb` prüfen; scanbd/saned abgeschaltet? `docker compose exec agent scanimage -L`; Container muss `privileged` laufen und `/dev/bus/usb` eingebunden haben. |
| Scanner „Ausgeschaltet / nicht verbunden“ | Scanner einschalten – der Agent sucht alle 20 s neu (oder unter System „Geräte suchen“). |
| Taste löst nichts aus | In der Übersicht die Kachel **Tastendrücke** prüfen, ob der Druck ankommt. Kommt er an, fehlt die Belegung. Kommt er nicht an, `BUTTON_POLL_INTERVAL` z. B. auf `0.15` senken. |
| Job bleibt „In Warteschlange“ | Kein Processor online – unter **System** prüfen. Das Log jedes Agents und Processors öffnet sich dort über das Terminal-Symbol (Live, filterbar, als Datei herunterladbar). |
| Zwei Pis erscheinen als ein Agent | Beide nutzen dasselbe `./spool`-Verzeichnis (z. B. per Image geklont) oder dieselbe `AGENT_ID`. `spool/agent-id` auf einem Pi löschen und den Agent neu starten. |
| Agent/Processor „offline“ | `docker compose logs` des Agents/Processors ansehen: Die erste Zeile mit `smartscan.connection` nennt die Ursache (Verbindung abgelehnt, Hostname unbekannt, HTTP 404 = keine smart-scan-Antwort unter der URL, HTTP 401 = falsches `NODE_TOKEN`, HTTP 502/503 = Reverse-Proxy erreicht den Controller nicht). Danach wird nur alle 5 min erinnert. Vom Gerät aus testen: `curl <CONTROLLER_URL>/healthz`. |
| Live-Fortschritt aktualisiert sich nicht (hinter Proxy) | Pufferung im Proxy abschalten (siehe B1). |
| Rückseite falsch erkannt | Im Job **Seiten bearbeiten** öffnen, die Seite unter „Entfernte Seiten“ wieder aufnehmen (oder umgekehrt entfernen) und übernehmen. Passiert es öfter: Empfindlichkeit im Profil anpassen und „Neu verarbeiten“. |
| Doppeleinzug stoppt den Scan | Gewollt (`df-action=Stop`). Bei Dokumenten mit aufgeklebten Belegen im Profil unter Geräte-Optionen `df-action` auf `Continue` setzen. |

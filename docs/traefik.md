# Controller hinter Traefik – mit abgesicherter Processor-Schnittstelle

Dieses Beispiel stellt den Controller hinter Traefik (v3) und trennt drei Zugänge:

| Wer | Hostname | Erreichbar | Absicherung |
|---|---|---|---|
| Browser (Weboberfläche) | `scan.example.de` | alles | nur LAN/VPN, Login der App |
| Agents (Raspberry Pis) | `scan.example.de` | nur `/api/agent/*` | nur LAN/VPN, `AGENT_TOKEN` |
| Processor im Internet | `scan-worker.example.de` | nur `/api/worker/*` und `/healthz` | feste Quell-IP, **Client-Zertifikat (mTLS)**, `WORKER_TOKEN`, Rate-Limit |

Die Dateien liegen unter [`deploy/controller/traefik/`](../deploy/controller/traefik/) und
[`deploy/processor/compose.internet.yml`](../deploy/processor/compose.internet.yml).

## Was braucht der Processor?

Der Processor spricht **ausschließlich** `/api/worker/…` an:

| Pfad | Zweck |
|---|---|
| `POST /api/worker/claim`, `/heartbeat` | Jobs abholen, „lebe noch“ |
| `GET /api/worker/jobs/{id}/pages/{n}` | Rohseiten eines Jobs laden |
| `POST /api/worker/jobs/{id}/progress`, `/analysis`, `/documents`, `/complete`, `/fail` | Fortschritt, Seitenanalyse, fertige Dateien, Abschluss |
| `POST /api/worker/log` | eigenes Log |

Er bekommt **keine Zugangsdaten der Speicherziele** – die Ablage macht der Controller selbst. Wer den
Processor-Server übernimmt, sieht also höchstens die Scans, die gerade verarbeitet werden, kommt aber
weder an die Weboberfläche noch an Nextcloud & Co.

Agents brauchen nur `/api/agent/…`. Die Weboberfläche nutzt `/`, `/static/…` und die übrigen `/api/…`-Pfade.

## Die Schutzschichten

1. **Eigener Hostname** für den Processor. Traefik leitet dort nur `/api/worker/*` und `/healthz` weiter,
   alles andere (Weboberfläche, `/api/agent`, Login) beantwortet Traefik selbst mit 404.
2. **IP-Freigabe** (`smartscan-worker-ip`): nur die öffentliche IP des Processor-Servers.
3. **mTLS** (`smartscan-mtls`): Ohne gültiges Client-Zertifikat bricht schon der TLS-Handshake ab –
   der Controller sieht die Anfrage gar nicht erst. Schützt auch, wenn sich die IP des Servers ändert
   oder geteilt wird.
4. **Getrennte Tokens**: Der Processor kennt nur `WORKER_TOKEN`. Damit kann er sich nicht als Agent
   ausgeben, und ein Agent-Token taugt nicht für die Processor-Schnittstelle. Zusätzlich prüft der
   Controller, dass `/api/worker` nur von `worker:…`-Kennungen und `/api/agent` nur von `agent:…`
   genutzt wird.
5. **Rate-Limit** gegen Missbrauch und Durchprobieren.

Weboberfläche und Agents bleiben im LAN/VPN (`smartscan-lan`). Von außen ist damit nur die schmale
Processor-Schnittstelle sichtbar – und die nur mit Zertifikat.

## 1. Traefik vorbereiten (statische Konfiguration)

```yaml
# traefik.yml
entryPoints:
  websecure:
    address: ":443"
    transport:
      respondingTimeouts:
        readTimeout: 300s     # Uploads großer Scans (Standard in v3: 60 s)
providers:
  docker:
    exposedByDefault: false
  file:
    directory: /etc/traefik/dynamic
    watch: true
certificatesResolvers:
  le:
    acme:
      email: admin@example.de
      storage: /letsencrypt/acme.json
      tlsChallenge: {}
```

`deploy/controller/traefik/dynamic/smart-scan.yml` nach `/etc/traefik/dynamic/` kopieren und anpassen:
LAN-Bereiche, **öffentliche IP des Processor-Servers**, Pfad zur CA.

Die Live-Anzeige der Weboberfläche nutzt Server-Sent Events – Traefik puffert nicht, es ist nichts weiter einzustellen.

## 2. Eigene CA und Client-Zertifikat erzeugen

Einmalig, z. B. auf dem Traefik-Host:

```bash
mkdir -p smartscan-pki && cd smartscan-pki
# CA (10 Jahre) – smartscan-ca.key sicher aufbewahren, nicht auf den Processor kopieren
openssl req -x509 -newkey rsa:4096 -sha256 -days 3650 -nodes \
  -keyout smartscan-ca.key -out smartscan-ca.crt -subj "/CN=smart-scan CA" \
  -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign"

# Client-Zertifikat für einen Processor (2 Jahre)
openssl req -newkey rsa:2048 -nodes -keyout processor.key -out processor.csr -subj "/CN=ocr-cloud"
printf "extendedKeyUsage=clientAuth\nkeyUsage=critical,digitalSignature,keyEncipherment\nauthorityKeyIdentifier=keyid\n" > client.ext
openssl x509 -req -in processor.csr -CA smartscan-ca.crt -CAkey smartscan-ca.key -CAcreateserial \
  -days 730 -sha256 -extfile client.ext -out processor.crt

# CA für Traefik bereitstellen
cp smartscan-ca.crt /etc/traefik/certs/
```

`processor.crt` und `processor.key` auf den Processor-Server nach `./certs/` kopieren
(`chmod 600 processor.key`). Für jeden weiteren Processor ein eigenes Zertifikat erzeugen – so lässt
sich einer gezielt sperren, indem man die CA tauscht oder ihm kein neues ausstellt.

## 3. Controller starten

```bash
cd deploy/controller/traefik
nano compose.yml        # Hostnamen, SECRET_KEY, ADMIN_PASSWORD, AGENT_TOKEN, WORKER_TOKEN
docker network create proxy   # falls noch nicht vorhanden
docker compose up -d
```

Tokens erzeugen z. B. mit `openssl rand -base64 32`. Unter **System → Dienste verbinden** zeigt die
Weboberfläche für Agent und Processor jeweils das passende Token an.

## 4. Processor im Internet

```bash
cd deploy/processor
nano compose.internet.yml   # CONTROLLER_URL, NODE_TOKEN (= WORKER_TOKEN), Zertifikatspfade
docker compose -f compose.internet.yml up -d
docker compose -f compose.internet.yml logs -f
# → „Verbunden mit Controller https://scan-worker.example.de“
```

## 5. Agents im LAN

```yaml
CONTROLLER_URL: https://scan.example.de
NODE_TOKEN: <AGENT_TOKEN>
```

Agents brauchen kein Client-Zertifikat. Wer sie zusätzlich absichern will, kann die TLS-Option auch
auf den Router `smartscan-agent` legen – dann aber mit eigenem Hostnamen (z. B. `scan-agent.example.de`),
weil Traefik TLS-Optionen pro Hostname (SNI) anwendet.

## 6. Prüfen

```bash
# ohne Zertifikat → Handshake schlägt fehl
curl -v https://scan-worker.example.de/healthz
# mit Zertifikat → {"ok":true}
curl --cert processor.crt --key processor.key https://scan-worker.example.de/healthz
# Weboberfläche über den Worker-Host → 404 (auch mit Zertifikat)
curl --cert processor.crt --key processor.key -o /dev/null -w "%{http_code}\n" https://scan-worker.example.de/
# falsches Token → 401
curl --cert processor.crt --key processor.key -X POST -H "X-Node-Id: worker:test" \
  -H "Authorization: Bearer falsch" https://scan-worker.example.de/api/worker/heartbeat
```

## Hinweise

- **Eigene Zertifikate pro Hostname**: `scan.example.de` und `scan-worker.example.de` sollten getrennte
  Zertifikate haben (so wie im Beispiel per `certresolver`), kein gemeinsames Wildcard-Zertifikat.
  Sonst könnten Browser eine bestehende HTTP/2-Verbindung zum anderen Host wiederverwenden, und die
  Trennung der TLS-Optionen greift nicht sauber.
- **Ohne mTLS** (einfachere Variante): Zeile `tls.options` im Router `smartscan-worker` weglassen.
  Dann schützen IP-Freigabe, Pfad-Beschränkung und `WORKER_TOKEN` – deutlich besser als den ganzen
  Controller freizugeben, aber ohne die Handshake-Sperre.
- **Ohne feste IP** des Processor-Servers: `smartscan-worker-ip` weglassen und auf mTLS setzen.
- **VPN statt Internet** (WireGuard/Tailscale) ist die noch engere Alternative: Dann ist gar nichts
  öffentlich erreichbar, und der Processor nutzt die VPN-Adresse.
- Das Log aller Zugriffe liefert Traefik (`accessLog`); der Controller protokolliert abgewiesene
  Tokens als HTTP 401/403.

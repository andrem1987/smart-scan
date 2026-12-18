# Lese-API für Smart Home und Skripte

smart-scan stellt unter `/api/v1` eine kleine, **nur lesende** API bereit: Zustand der Scanner (ein, aus, Ruhemodus, Papier, scannt …), letzter Tastendruck, aktueller und letzter Job sowie eine Übersicht über Warteschlange, Agents und Processoren. Gedacht ist sie für openHAB, Home Assistant, Node-RED oder eigene Skripte.

## API-Schlüssel

1. In smart-scan oben rechts auf den Avatar → **Mein Konto** → **API-Schlüssel** → **Schlüssel erzeugen**.
2. Einen Namen vergeben (z. B. „Home Assistant“). Der Schlüssel (`ssk_…`) wird **nur einmal** angezeigt – gleich kopieren.
3. Bei jeder Anfrage mitschicken, entweder als
   - `Authorization: Bearer ssk_…` oder
   - `X-API-Key: ssk_…`

Ein Schlüssel hat die Rechte seines Benutzers: Normale Benutzer sehen nur ihre eigenen Jobs und die Tasten-Scans, Admins alle. Ist der Benutzer auf bestimmte Scanner beschränkt (Administration → Benutzer → Scanner-Zugriff), liefert die API auch nur diese Scanner und deren Tasten-Scans. Er kann aber **nichts ändern oder starten** und gilt **nur für `/api/v1`** – die übrigen Endpunkte der Weboberfläche lehnen ihn ab. Unter **Mein Konto** steht, wann und von welcher Adresse jeder Schlüssel zuletzt benutzt wurde; über den Papierkorb wird er sofort widerrufen. Wird der Benutzer deaktiviert oder gelöscht, sind auch seine Schlüssel ungültig.

> Der Schlüssel wird im Klartext übertragen. Außerhalb des eigenen Netzes smart-scan nur über HTTPS (Reverse-Proxy) erreichbar machen.

```bash
curl -H "Authorization: Bearer ssk_…" http://scan-server:8080/api/v1/scanners
```

## Endpunkte

| Abruf | Inhalt |
|---|---|
| `GET /api/v1/status` | Version, Anzahl Scanner (online, im Ruhemodus, scannend), Agents, Processoren, Jobs (aktiv, in Warteschlange, zur Prüfung) |
| `GET /api/v1/scanners` | alle Scanner (Liste wie unten) |
| `GET /api/v1/scanners/{nummer oder name}` | ein Scanner – z. B. `/scanners/1` oder `/scanners/Büro` (Groß-/Kleinschreibung egal) |
| `GET /api/v1/jobs?limit=10&scanner_id=1&state=failed,done` | letzte Jobs, neueste zuerst (alle Parameter optional, `limit` bis 100) |
| `GET /api/v1/jobs/{id}` | ein Job; statt der vollen ID reichen die ersten 8 Zeichen |

### Scanner

```json
{
  "id": 1,
  "name": "Büro",
  "model": "FUJITSU fi-6130dj",
  "enabled": true,
  "agent": "buero-pi",
  "agent_online": true,
  "state": "standby",
  "label": "Eingeschaltet (Energiesparmodus)",
  "online": true,
  "power": true,
  "standby": true,
  "busy": false,
  "paper": false,
  "error": null,
  "function": 1,
  "last_button": { "button": "scan", "function": 1, "at": "2026-12-18T10:55:50Z",
                   "action": "Scan mit „Rechnungen“", "job_id": "06a983c2-…" },
  "current_job": null,
  "last_job": { "id": "…", "short": "06a983c2", "state": "done", "profile": "Rechnungen",
                "pages": 6, "pages_kept": 4, "documents": 1, "message": "…",
                "created_at": "…Z", "finished_at": "…Z", "…": "…" }
}
```

| Feld | Bedeutung |
|---|---|
| `state` | `ready` bereit · `standby` Ruhemodus · `busy` scannt · `off` aus/nicht verbunden · `error` Fehler · `checking` Verbindung wird geprüft · `unknown` Agent offline · `moved` hängt jetzt an einem anderen Agent |
| `online` | Scanner eingeschaltet und erreichbar (`ready`, `standby`, `busy` oder `error`) |
| `power`, `standby`, `busy`, `paper` | immer `true`/`false` – praktisch für Schalter/Binärsensoren. `paper` = Papier im Einzug |
| `function` | Funktionsnummer im Display des Scanners (fi-6130: Taste „Function“) |
| `last_button` | letzter Tastendruck seit dem Start des Controllers, sonst `null`. `action` ist z. B. „Scan mit „Profil““ oder **„keine Belegung“** – so lässt sich eine freie Taste/Funktion als Auslöser im Smart Home nutzen |
| `current_job` | laufender Job (auch „wartet auf Prüfung“), sonst `null` |
| `last_job` | zuletzt abgeschlossener Job. `state`: `done`, `partial`, `failed`, `cancelled` |

Zeitangaben sind UTC (ISO 8601 mit `Z`). Die Werte ändern sich, sobald der Agent sie meldet (alle paar Sekunden). Ein Abfrageintervall von 10–30 s reicht für Statusanzeigen; für Tasten als Auslöser eher 5–10 s.

## Home Assistant

Vollständiges Beispiel: [`examples/homeassistant/smartscan.yaml`](examples/homeassistant/smartscan.yaml) – als Package einbinden:

```yaml
# configuration.yaml
homeassistant:
  packages:
    smartscan: !include smartscan.yaml
```

```yaml
# secrets.yaml
smartscan_auth: "Bearer ssk_DEIN_SCHLUESSEL"
```

Das Package legt über die REST-Integration an:

- `sensor.scanner_buero_zustand` – „Bereit“, „Ruhemodus“, „Scannt“, „Aus“ … (Attribute: Funktion, Fehler, aktueller/letzter Job)
- `binary_sensor.scanner_buero_eingeschaltet`, `…_ruhemodus`, `…_papier_eingelegt`, `…_scannt`, `…_fehler`
- `sensor.scanner_buero_funktion`, `sensor.scanner_buero_letzter_job`, `sensor.scanner_buero_letzte_taste` (Zeitstempel mit Taste, Funktion, Aktion als Attribute; „unbekannt“, bis seit dem Controller-Start eine Taste gedrückt wurde)
- `sensor.smart_scan_jobs_aktiv`, `…_jobs_zur_prufung`, `…_processoren_online`

Dazu drei Beispiel-Automationen: Meldung bei fehlgeschlagenem Scan, Licht aus beim Ruhemodus und eine **freie Taste als Lichtschalter**.

Kurzform für nur einen Wert:

```yaml
rest:
  - resource: http://scan-server:8080/api/v1/scanners/1
    headers:
      Authorization: !secret smartscan_auth
    binary_sensor:
      - name: "Scanner Ruhemodus"
        value_template: "{{ value_json.standby }}"
```

Nach dem Einbinden: **Entwicklerwerkzeuge → YAML → Konfiguration prüfen**, dann neu starten (bzw. „REST-Entitäten neu laden“).

## openHAB

Beispiele für openHAB 4/5 (dateibasiert) unter [`examples/openhab/`](examples/openhab/):

| Datei | Ziel |
|---|---|
| [`smartscan.things`](examples/openhab/smartscan.things) | `$OPENHAB_CONF/things/` – HTTP-Things für einen Scanner und die Übersicht |
| [`smartscan.items`](examples/openhab/smartscan.items) | `$OPENHAB_CONF/items/` – Items mit Gruppe `gScannerBuero` |
| [`smartscan.map`](examples/openhab/smartscan.map) | `$OPENHAB_CONF/transform/` – Zustände auf Deutsch |
| [`smartscan.rules`](examples/openhab/smartscan.rules) | `$OPENHAB_CONF/rules/` – Meldung bei Fehlern, Ruhemodus, freie Taste als Schalter |

Vorher die Add-ons **HTTP Binding**, **JSONPath Transformation** und **Map Transformation** installieren. Im Thing die Adresse, die Scanner-Nummer und den Schlüssel eintragen:

```java
Thing http:url:smartscan_buero "Scanner Büro" [
    baseURL="http://scan-server:8080/api/v1/scanners/1",
    headers="Authorization=Bearer ssk_DEIN_SCHLUESSEL",
    refresh=15, timeout=5000
] {
    Channels:
        Type string : state   "Zustand"   [ stateTransformation="JSONPATH:$.state" ]
        Type switch : standby "Ruhemodus" [ stateTransformation="JSONPATH:$.standby", onValue="true", offValue="false" ]
        // … weitere Kanäle in examples/openhab/smartscan.things
}
```

```java
Switch Scanner_Buero_Ruhemodus "Ruhemodus" <moon> { channel="http:url:smartscan_buero:standby" }
```

Hinweis: Solange seit dem Controller-Start keine Taste gedrückt wurde, ist `last_button` leer – die Kanäle für die letzte Taste melden dann eine JSONPath-Warnung im Log und bleiben `UNDEF`.

## Weitere Beispiele

```bash
# Alle Scanner im Ruhemodus?
curl -s -H "X-API-Key: ssk_…" http://scan-server:8080/api/v1/scanners | jq '.[] | {name, state}'

# Fehlgeschlagene Jobs der letzten Zeit
curl -s -H "X-API-Key: ssk_…" "http://scan-server:8080/api/v1/jobs?state=failed&limit=5"
```

# SANE-Backends – Übersicht

Der smart-scan-Agent spricht Scanner über **SANE** an. Für jede Gerätefamilie gibt es ein eigenes *Backend* (Treiber). Welche Backends der Agent lädt, steuert die Einstellung `SANE_BACKENDS` in der `compose.yml`:

```yaml
SANE_BACKENDS: fujitsu,canon_dr      # nur diese Backends laden
# leer lassen = alle Backends laden
```

**Warum einschränken?** Beim Suchen fragt SANE jedes geladene Backend. Netzwerk-Backends (in der Tabelle mit 🌐 markiert) durchsuchen dabei das LAN per mDNS, SNMP oder Broadcast. Das kostet Zeit und kann in manchen Netzen hängen. Mit einer kurzen Liste findet der Agent die Geräte schneller und zuverlässiger.

**Welches Backend brauche ich?** Am einfachsten einmal mit allen Backends suchen. Der Teil vor dem ersten Doppelpunkt ist das Backend:

```bash
docker compose exec agent sh -c 'cp /etc/sane.d/dll.conf.orig /etc/sane.d/dll.conf 2>/dev/null; scanimage -L'
# device `canon_dr:libusb:001:007' is a CANON DR-C225 sheetfed scanner   →  canon_dr
```

Alternativ das Modell in der offiziellen Liste suchen: <http://www.sane-project.org/sane-supported-devices.html>. Dort steht pro Modell das Backend und der Unterstützungsgrad (*complete*, *good*, *basic*, *minimal*, *untested*, *unsupported*).

**Legende**

| Zeichen | Bedeutung |
|---|---|
| 📄 | Einzug (ADF), oft Duplex – ideal für smart-scan |
| 🌐 | unterstützt Netzwerkgeräte bzw. sucht im Netzwerk |
| 🔌 | braucht eine Firmware-Datei des Herstellers (siehe Hinweis) |
| 🕰️ | ältere SCSI- oder Parallelport-Geräte |

Die Beispielmodelle sind eine Auswahl, keine vollständige Liste. Viele Backends unterstützen weit mehr Geräte.

---

## 1. Dokumentenscanner (Einzug, Duplex)

Für smart-scan am besten geeignet: Stapelverarbeitung, Duplex, oft Tasten am Gerät.

| Backend | Hersteller | Geräte / Hinweise |
|---|---|---|
| `fujitsu` 📄 | Fujitsu, Ricoh (PFU) | fi-Serie (z. B. fi-4120C, fi-5120C, **fi-6130**, fi-7160, fi-8170), M309x/M409x, einige ScanSnap/iX. Gerätename enthält die Seriennummer, Tasten (Scan, Send to, Funktionsnummer) werden gemeldet. |
| `epjitsu` 📄🔌 | Fujitsu | ScanSnap S300/S300M/S1300/S1300i/S1100/S1100i, fi-60F/fi-65F. Benötigt die Firmware-Datei (`*.nal`) aus dem Windows-Treiber. |
| `canon_dr` 📄 | Canon | imageFORMULA DR-Serie (z. B. DR-2010C, DR-2050C, DR-2580C, DR-C125, DR-C225, DR-M160) und P-208/P-215. Gerätename enthält den USB-Port (smart-scan ordnet nach Umstecken automatisch neu zu). |
| `avision` 📄 | Avision, HP, Minolta, Xerox, Visioneer u. a. | Sehr viele Einzug- und Flachbettscanner, u. a. Avision AV-Serie, einige HP ScanJet und Xerox DocuMate. |
| `epsonds` 📄🌐 | Epson | DS-Dokumentenscanner (z. B. DS-410, DS-510, DS-530, DS-570W, DS-60000) und neuere ES-/FF-Modelle. |
| `kvs1025` 📄 | Panasonic | KV-S1020C, KV-S1025C, KV-S1045C. |
| `kvs20xx` 📄 | Panasonic | KV-S2025C, KV-S2026C, KV-S2028C, KV-S2045C, KV-S2046C, KV-S2048C. |
| `kvs40xx` 📄 | Panasonic | Produktionsscanner KV-S4065C, KV-S4085C, KV-S7075C. |
| `kodak` 📄🕰️ | Kodak | Produktionsscanner der i-Serie (SCSI), größtenteils ungetestet. |
| `matsushita` 📄🕰️ | Panasonic | KV-SS25/KV-SS25D und weitere SCSI-Modelle. |
| `hs2p` 📄🕰️ | Ricoh | IS450 und verwandte SCSI-Modelle (Duplex, Endorser). |
| `bh` 📄🕰️ | Bell+Howell | Copiscan II (SCSI, Remote SCSI Controller). |
| `cardscan` | Corex/Dymo, Sanford | Visitenkartenscanner CardScan 800c u. a. |

## 2. Multifunktionsgeräte und Netzwerkscanner

| Backend | Hersteller | Geräte / Hinweise |
|---|---|---|
| `escl` 🌐📄 | Brother, Canon, Epson, HP, Ricoh, Xerox u. v. m. | Treiberlos über **AirScan/eSCL** – die meisten aktuellen Netzwerk-Multifunktionsgeräte. Findet Geräte per mDNS; im Container ohne Avahi ggf. Adresse manuell in `/etc/sane.d/escl.conf` eintragen. Alternative: `airscan` (siehe Abschnitt 6). |
| `pixma` 🌐📄 | Canon | PIXMA, MAXIFY, imageCLASS/i-SENSYS-Multifunktionsgeräte per USB und Netzwerk (BJNP/MFNP), teils mit ADF. Als „experimentell“ markierte Modelle sind standardmäßig deaktiviert (siehe `man sane-pixma`). |
| `epson2` 🌐📄 | Epson | Perfection-, Expression-, WorkForce-, Stylus-Geräte, viele mit ADF, per USB und Netzwerk. Größtes Backend (über 500 Modelle). |
| `xerox_mfp` 🌐📄 | Xerox, Samsung, Dell | Laser-Multifunktionsgeräte, z. B. Phaser 3200MFP, WorkCentre 3119/3215/3225, Samsung SCX-Serie. |
| `magicolor` 🌐 | Konica Minolta | magicolor 1690MF, 4690MF. Sucht per SNMP im Netz. |
| `kodakaio` 🌐 | Kodak, Advent | Tintenstrahl-Multifunktionsgeräte ESP 5200 … ESP 9250, Hero 5.1 … 9.1. |
| `dell1600n_net` 🌐 | Dell | Dell 1600n (nur Netzwerk). |
| `hpljm1005` | HP | LaserJet M1005 MFP, M1120/M1120n MFP. |
| `ricoh2` | Ricoh | SG-3100SNw/SFNw, SP-100SU, SP-111SU/SP-112SU. |
| `lexmark` | Lexmark, Dell | X1100-Serie (X1130, X1150, X1170, X1180, X1185). |

## 3. Flachbettscanner (USB)

Funktionieren mit smart-scan, scannen aber nur eine Seite pro Vorgang (kein Einzug). Die Leerseitenerkennung ist dann nicht nötig – im Profil „Nur Vorderseite“ wählen.

| Backend | Hersteller | Geräte / Hinweise |
|---|---|---|
| `genesys` | Canon, Plustek, HP, Visioneer, Medion u. a. | Viele CanoScan LiDE (z. B. 35, 60, 100, 110, 120, 200, 210, 220, 300, 400, 700F), Plustek OpticFilm/OpticBook, HP ScanJet G4010/G4050. |
| `canon_lide70` | Canon | CanoScan LiDE 70 und LiDE 600(F). |
| `canon630u` | Canon | CanoScan FB630U, FB636U. |
| `plustek` | Plustek, Canon, HP, Epson, Genius, UMAX, Mustek | Plustek OpticPro U/UT, CanoScan N650U/N670U/N1220U/LiDE 20/25/30, HP ScanJet 2100c/2200c, Epson Perfection 1250/1260. |
| `gt68xx` 🔌 | Mustek, Plustek, Genius, Artec, Lexmark, Fujitsu u. a. | Mustek BearPaw, Plustek OpticSlim, Genius ColorPage. Firmware-Datei nötig. |
| `snapscan` 🔌 | AGFA, Acer/BenQ, Epson, Guillemot | AGFA SnapScan, Acer/BenQ ScanWit, Epson Perfection 1270/1670/2480/2580/3490/3590 (Firmware nötig für Epson- und einige Acer-Modelle). |
| `mustek_usb` | Mustek, Trust | ScanExpress 600 CU, 1200 CU (Plus), 1200 UB. |
| `mustek_usb2` | Mustek | BearPaw 2448TA Pro. |
| `ma1509` | Mustek | BearPaw 1200F. |
| `umax1220u` | UMAX | Astra 1220U, 1600U, 2000U, 2100U. |
| `umax` | UMAX, Linotype-Hell, Epson, EDGE u. a. | Viele UMAX-Flachbetten (SCSI und einige USB, z. B. Astra 2200). |
| `niash` | HP, Agfa, Trust | HP ScanJet 3300c, 3400c, 4300c, Agfa SnapScan Touch. |
| `hp3500` | HP | ScanJet 3500c, 3530c, 3570c. |
| `hp3900` | HP, UMAX, BenQ | ScanJet 3800, 3970c, 4070, 4370, G2710, G3010, G3110 u. a. |
| `hp4200` | HP | ScanJet 4200C. |
| `hp5400` | HP | ScanJet 5400c, 5470c, 5490c. |
| `hp5590` 📄 | HP | ScanJet 4500C, 4570C, 5500C, 5550C, 5590, 7650 – teils mit ADF. |
| `rts8891` | UMAX, HP | Astra 4400/4450, ScanJet 4400c/4470c. |
| `sm3600` | Microtek | ScanMaker 3600, 3700, 3750. |
| `sm3840` | Microtek | ScanMaker 3840, 4800. |
| `artec_eplus48u` | Artec, Medion, Trust, Memorex u. a. | Artec E+ 48U und baugleiche Geräte. |
| `u12` | Plustek, Genius | OpticPro U12/UT12 (frühe Versionen), ColorPage Vivid III V2. |

## 4. Film- und Diascanner

| Backend | Hersteller | Geräte / Hinweise |
|---|---|---|
| `coolscan3` | Nikon | Coolscan III/IV/V, LS-30, LS-40 ED, LS-50 ED, LS-5000, LS-8000, LS-9000 ED. |
| `coolscan` 🕰️ | Nikon | Ältere SCSI-Modelle LS-20, LS-30, LS-1000, LS-2000. |
| `pieusb` | Reflecta, PIE | Reflecta ProScan 7200/10T, CrystalScan, DigitDia, PowerSlide u. a. |

Für Dokumente nicht sinnvoll, funktionieren mit smart-scan aber grundsätzlich.

## 5. Ältere Geräte (SCSI / Parallelport) 🕰️

Meist nur noch historisch relevant. Am Raspberry Pi bräuchten SCSI-Geräte zusätzlich einen USB-SCSI-Adapter.

| Backend | Hersteller | Geräte |
|---|---|---|
| `abaton` | Abaton | Scan 300/GS, 300/S |
| `agfafocus` | AGFA, Siemens | Focus Color (Plus), Focus GS, Focus Lineart |
| `apple` | Apple | Apple Scanner, OneScanner, Color OneScanner |
| `artec` | Artec/Ultima, BlackWidow, Plustek | AT3, A6000C (Plus), AT6, AT12, AM12S |
| `as6e` | Artec, Trust, Dexxa | AS6E (Parallelport) |
| `canon` | Canon | CanoScan 300, 600, 620S, 2700F, FS2710S |
| `dmc` | Polaroid | Digital Microscope Camera |
| `hp` | HP | ScanJet (SCSI) Plus, IIc, IIp, IIcx, 3c, 4c, 5p, 6100C, 6200C u. a. |
| `ibm` | IBM, Ricoh | IBM 2456, Ricoh IS-410/IS-420/IS-430 |
| `leo` | LEO, Across, Genius | LEOScan S3, FS-1130 |
| `microtek` | Microtek, Agfa, Vobis, Genius | ScanMaker (SCSI) |
| `microtek2` | Microtek, Vobis, Genius | ScanMaker E3plus, X6, V6USL u. a. |
| `mustek` | Mustek, Trust, Primax | Paragon-Serie (SCSI/Parallelport) |
| `nec` | NEC | PC-IN500/4C |
| `pie` | PIE, Devcom, Adlib | ScanAce, 9636PRO u. a. |
| `ricoh` | Ricoh | IS50, IS60 |
| `s9036` | Siemens | 9036 Flachbettscanner |
| `sceptre` | Sceptre, Komodo | Vividscan S1200 |
| `sharp` | Sharp | JX-250, JX-320, JX-330, JX-350, JX-610 |
| `sp15c` | Fujitsu | ScanPartner 15C, 600C |
| `tamarack` | Tamarack | Artiscan 6000C, 8000C, 12000C |
| `teco1`, `teco2`, `teco3` | Relisys, Primax, Mustek, Plustek, Trust u. a. | Diverse SCSI-Flachbetten mit TECO-Chipsatz |

## 6. Sonstige Backends

| Backend | Zweck |
|---|---|
| `net` 🌐 | Greift auf einen Scanner an einem anderen Rechner zu, auf dem `saned` läuft. Mit smart-scan nicht nötig – dort einfach einen eigenen Agent starten. Sollte normalerweise **nicht** geladen werden. |
| `v4l` | Video4Linux: Webcams, TV-Karten, Capture-Geräte. Für smart-scan irrelevant; taucht sonst als „Scanner“ auf (`IGNORE_DEVICES: v4l:` oder in `SANE_BACKENDS` weglassen). |
| `qcam` | Connectix QuickCam (Parallelport). |
| `pint` | Scanner-Schnittstelle von BSD-Systemen, unter Linux ohne Funktion. |
| `test` | Virtueller Testscanner, nützlich zum Ausprobieren ohne Hardware (in vielen Distributionen auskommentiert). Für smart-scan gibt es stattdessen den Simulator (`SMARTSCAN_SIMULATE=1`). |
| `gphoto2`, `dc25`, `dc210`, `dc240`, `stv680` | Digitalkameras als Bildquelle – für Dokumente nicht relevant. |

## 7. Backends außerhalb von sane-backends

Diese gehören nicht zum Standardpaket und müssen ins Agent-Image nachinstalliert werden: per Build-Argument `EXTRA_PACKAGES`, z. B.

```bash
docker build -f agent/Dockerfile --build-arg EXTRA_PACKAGES="sane-airscan" -t smart-scan-agent .
```

| Backend | Paket | Geräte / Hinweise |
|---|---|---|
| `airscan` 🌐📄 | `sane-airscan` | Treiberlos über **eSCL und WSD** (Web Services for Devices). Unterstützt praktisch alle aktuellen Netzwerk-Multifunktionsgeräte von Brother, Canon, Epson, HP, Kyocera, Ricoh, Samsung, Xerox u. a. – meist die einfachste Lösung für Netzwerkgeräte. Geräte lassen sich in `/etc/sane.d/airscan.conf` fest eintragen. |
| `hpaio` 📄🌐 | `libsane-hpaio` (HPLIP) | HP-Multifunktionsgeräte und Scanner inkl. ADF. Manche Modelle brauchen das proprietäre HP-Plugin. |
| `utsushi` 📄 | `utsushi` (wenn in der Debian-Version verfügbar) | Freier Epson-Treiber für neuere DS- und WorkForce-Modelle. |
| `ipp-usb` (Dienst) | `ipp-usb` | Macht USB-Multifunktionsgeräte, die IPP-over-USB beherrschen, als eSCL-Gerät verfügbar – danach über `escl`/`airscan` nutzbar. |
| Herstellertreiber | Brother `brscan4/5`, Canon `scangearmp2`, Epson Image Scan!, Fujitsu PaperStream | Proprietär, oft nur für x86 (amd64) – auf dem Raspberry Pi meist nicht nutzbar. Vorher prüfen, ob `escl`/`airscan` reicht. |

---

### Firmware-Dateien (🔌)

Einige USB-Scanner laden beim Start eine Firmware, die nicht frei verteilt werden darf. Die Datei stammt aus dem Windows-Treiber des Herstellers und wird in den Agent-Container gemountet, z. B.:

```yaml
volumes:
  - ./firmware:/usr/share/sane/epjitsu:ro      # z. B. 1300i_0D12.nal für ScanSnap S1300i
```

Den genauen Pfad nennt die Handbuchseite des Backends (`man sane-epjitsu`, `man sane-gt68xx`, `man sane-snapscan`) bzw. die Konfigurationsdatei unter `/etc/sane.d/<backend>.conf`.

### Gerätenamen und smart-scan

- **Mit Seriennummer** (z. B. `fujitsu:fi-6130dj:88594`): bleibt beim Umstecken gleich.
- **Mit USB-Port** (z. B. `canon_dr:libusb:001:007`, `genesys:libusb:…`, `pixma:…`): ändert sich beim Umstecken. smart-scan ordnet den Scanner automatisch neu zu, solange am selben Agent nur ein Gerät dieses Modells hängt.
- **Netzwerkgeräte** (z. B. `escl:https://192.168.1.50:443`, `airscan:e0:…`): Name hängt an der Adresse – dem Gerät eine feste IP geben.

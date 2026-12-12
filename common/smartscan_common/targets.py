"""Speicherziele für fertige Dokumente.

Jeder Typ beschreibt seine Felder (für die Weboberfläche) und implementiert
``test(cfg)`` sowie ``upload(cfg, local_file, remote_dir, filename)``.
Felder mit ``secret: True`` werden in der Datenbank verschlüsselt und in der
Oberfläche nie im Klartext zurückgegeben.
"""
from __future__ import annotations

import io
import json
import mimetypes
import os
import posixpath
import shutil
import smtplib
import ssl
from email.message import EmailMessage
from typing import Any
from urllib.parse import quote

def _f(name, label, type="text", required=False, default=None, secret=False, help=None, options=None):
    d = {"name": name, "label": label, "type": type, "required": required, "default": default, "secret": secret}
    if help:
        d["help"] = help
    if options:
        d["options"] = options
    return d


class TargetError(Exception):
    pass


def mime(filename: str) -> str:
    return mimetypes.guess_type(filename)[0] or "application/octet-stream"


# Kategorien für die Weboberfläche (Reihenfolge = Anzeige)
CATEGORIES = [
    {"key": "cloud", "label": "Cloud & Online-Speicher", "icon": "cloud", "color": "#2c6db5"},
    {"key": "netz", "label": "Netzwerk & Server", "icon": "server", "color": "#3c8c9a"},
    {"key": "dms", "label": "Dokumentenmanagement", "icon": "doc", "color": "#7a5cc7"},
    {"key": "versand", "label": "Versand & Integration", "icon": "send", "color": "#c27a2c"},
]


class Target:
    type: str = ""
    category: str = "netz"
    label: str = ""
    description: str = ""
    fields: list[dict] = []

    def test(self, cfg: dict) -> str:
        raise NotImplementedError

    def upload(self, cfg: dict, local_file: str, remote_dir: str, filename: str) -> str:
        raise NotImplementedError

    def upload_many(self, cfg: dict, files: list[tuple[str, str]], remote_dir: str) -> list[dict]:
        """Alle Dateien eines Dokuments (PDF, TIFF, Einzelseiten …). → [{file, ok, location|error}]"""
        out = []
        for local, name in files:
            try:
                out.append({"file": name, "ok": True, "location": self.upload(cfg, local, remote_dir, name)})
            except Exception as exc:  # noqa: BLE001
                out.append({"file": name, "ok": False, "error": f"{type(exc).__name__}: {exc}"})
        return out


def _join(*parts: str) -> str:
    p = posixpath.join(*[x.strip("/") for x in parts if x and x.strip("/")])
    return p


# --------------------------------------------------------------------- lokal
class LocalTarget(Target):
    type = "local"
    category = "netz"
    label = "Lokaler Ordner / Volume"
    description = "Ablage in einem in den Container gemounteten Ordner (z. B. Paperless-Consume-Ordner, NAS-Mount)."
    fields = [_f("path", "Basisordner im Container", required=True, default="/output",
                 help="Muss als Volume in den Controller-Container gemountet sein.")]

    def test(self, cfg):
        base = cfg["path"]
        if not os.path.isdir(base):
            raise TargetError(f"Ordner {base} existiert nicht im Container")
        probe = os.path.join(base, ".smartscan-test")
        with open(probe, "w") as fh:
            fh.write("ok")
        os.remove(probe)
        return f"Ordner {base} ist beschreibbar"

    def upload(self, cfg, local_file, remote_dir, filename):
        target_dir = os.path.join(cfg["path"], remote_dir)
        os.makedirs(target_dir, exist_ok=True)
        dest = _unique_local(os.path.join(target_dir, filename))
        shutil.copyfile(local_file, dest)
        return dest


def _unique_local(path: str) -> str:
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path)
    i = 2
    while os.path.exists(f"{stem}_{i}{ext}"):
        i += 1
    return f"{stem}_{i}{ext}"


# -------------------------------------------------------------------- WebDAV
class WebDavTarget(Target):
    type = "webdav"
    category = "cloud"
    label = "WebDAV (Nextcloud, ownCloud, …)"
    description = "Upload per WebDAV. Nextcloud-URL: https://cloud.example.de/remote.php/dav/files/BENUTZER/"
    fields = [
        _f("url", "WebDAV-Basis-URL", required=True, help="Nextcloud: https://HOST/remote.php/dav/files/BENUTZER/"),
        _f("username", "Benutzer", required=True),
        _f("password", "Passwort / App-Passwort", "password", required=True, secret=True,
           help="Bei Nextcloud ein App-Passwort verwenden (Einstellungen → Sicherheit)."),
        _f("path", "Basisordner", default="Scans"),
        _f("verify_tls", "TLS-Zertifikat prüfen", "bool", default=True),
    ]

    def _session(self, cfg):
        import requests
        s = requests.Session()
        s.auth = (cfg["username"], cfg["password"])
        s.verify = bool(cfg.get("verify_tls", True))
        return s

    def _url(self, cfg, path):
        return cfg["url"].rstrip("/") + "/" + quote(path.strip("/"))

    def test(self, cfg):
        s = self._session(cfg)
        r = s.request("PROPFIND", self._url(cfg, cfg.get("path") or ""), headers={"Depth": "0"}, timeout=20)
        if r.status_code == 404:
            return "Verbindung ok – Basisordner existiert noch nicht und wird beim ersten Upload angelegt"
        if r.status_code not in (200, 207):
            raise TargetError(f"PROPFIND lieferte HTTP {r.status_code}")
        return "Verbindung ok"

    def upload(self, cfg, local_file, remote_dir, filename):
        s = self._session(cfg)
        full_dir = _join(cfg.get("path") or "", remote_dir)
        cur = ""
        for seg in [p for p in full_dir.split("/") if p]:
            cur = f"{cur}/{seg}" if cur else seg
            r = s.request("MKCOL", self._url(cfg, cur), timeout=30)
            if r.status_code not in (201, 405, 301):  # 405 = existiert bereits
                raise TargetError(f"MKCOL {cur}: HTTP {r.status_code}")
        name = filename
        stem, ext = posixpath.splitext(filename)
        for i in range(1, 100):
            r = s.head(self._url(cfg, _join(full_dir, name)), timeout=20)
            if r.status_code == 404:
                break
            name = f"{stem}_{i + 1}{ext}"
        with open(local_file, "rb") as fh:
            r = s.put(self._url(cfg, _join(full_dir, name)), data=fh, timeout=300,
                      headers={"Content-Type": mime(name)})
        if r.status_code not in (200, 201, 204):
            raise TargetError(f"PUT: HTTP {r.status_code}")
        return _join(full_dir, name)


# ----------------------------------------------------------------- FTP/FTPS
class FtpTarget(Target):
    type = "ftp"
    category = "netz"
    label = "FTP / FTPS"
    description = "Klassisches FTP, optional mit expliziter TLS-Verschlüsselung (FTPS)."
    fields = [
        _f("host", "Server", required=True),
        _f("port", "Port", "number", default=21),
        _f("username", "Benutzer", required=True),
        _f("password", "Passwort", "password", secret=True),
        _f("tls", "FTPS (explizites TLS)", "bool", default=True),
        _f("passive", "Passiver Modus", "bool", default=True),
        _f("path", "Basisordner", default="/scans"),
    ]

    def _connect(self, cfg):
        import ftplib
        cls = ftplib.FTP_TLS if cfg.get("tls", True) else ftplib.FTP
        ftp = cls()
        ftp.connect(cfg["host"], int(cfg.get("port") or 21), timeout=30)
        ftp.login(cfg["username"], cfg.get("password") or "")
        if cfg.get("tls", True):
            ftp.prot_p()
        ftp.set_pasv(bool(cfg.get("passive", True)))
        return ftp

    def test(self, cfg):
        ftp = self._connect(cfg)
        pwd = ftp.pwd()
        ftp.quit()
        return f"Anmeldung ok (Arbeitsverzeichnis {pwd})"

    def upload(self, cfg, local_file, remote_dir, filename):
        import ftplib
        ftp = self._connect(cfg)
        try:
            full = "/" + _join(cfg.get("path") or "", remote_dir)
            ftp.cwd("/")
            for seg in [p for p in full.split("/") if p]:
                try:
                    ftp.cwd(seg)
                except ftplib.error_perm:
                    ftp.mkd(seg)
                    ftp.cwd(seg)
            try:
                existing = set(ftp.nlst())
            except ftplib.error_perm:  # manche Server melden 550 bei leerem Ordner
                existing = set()
            name = _unique_name(filename, existing)
            with open(local_file, "rb") as fh:
                ftp.storbinary(f"STOR {name}", fh)
            return _join(full, name)
        finally:
            try:
                ftp.quit()
            except Exception:
                pass


def _unique_name(filename: str, existing: set[str]) -> str:
    existing = {posixpath.basename(e) for e in existing}
    if filename not in existing:
        return filename
    stem, ext = posixpath.splitext(filename)
    i = 2
    while f"{stem}_{i}{ext}" in existing:
        i += 1
    return f"{stem}_{i}{ext}"


# ---------------------------------------------------------------- SFTP/SSH
class SftpTarget(Target):
    type = "sftp"
    category = "netz"
    label = "SFTP / SSH"
    description = ("Upload per SSH (SFTP). Optional wird nach dem Upload ein Befehl per SSH ausgeführt, "
                   "z. B. um ein Skript auf dem Zielsystem anzustoßen. {file} wird durch den Zielpfad ersetzt.")
    fields = [
        _f("host", "Server", required=True),
        _f("port", "Port", "number", default=22),
        _f("username", "Benutzer", required=True),
        _f("password", "Passwort", "password", secret=True, help="Leer lassen, wenn ein Schlüssel verwendet wird."),
        _f("private_key", "Privater Schlüssel (PEM/OpenSSH)", "textarea", secret=True),
        _f("key_passphrase", "Schlüssel-Passphrase", "password", secret=True),
        _f("host_fingerprint", "Host-Key-Fingerprint (SHA256:…)", help="Leer = beim ersten Test anzeigen, danach eintragen."),
        _f("path", "Basisordner", default="scans"),
        _f("post_command", "Befehl nach Upload (optional)", help='z. B. /usr/local/bin/import.sh "{file}"'),
    ]

    def _connect(self, cfg):
        import base64
        import hashlib
        import paramiko
        pkey = None
        if cfg.get("private_key"):
            last = None
            for cls in (paramiko.Ed25519Key, paramiko.ECDSAKey, paramiko.RSAKey):
                try:
                    pkey = cls.from_private_key(io.StringIO(cfg["private_key"]), password=cfg.get("key_passphrase") or None)
                    break
                except Exception as exc:  # noqa: BLE001
                    last = exc
            if pkey is None:
                raise TargetError(f"Privater Schlüssel nicht lesbar: {last}")
        transport = paramiko.Transport((cfg["host"], int(cfg.get("port") or 22)))
        transport.banner_timeout = 30
        transport.start_client(timeout=30)
        key = transport.get_remote_server_key()
        fp = "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")
        expected = (cfg.get("host_fingerprint") or "").strip()
        if expected and expected != fp:
            transport.close()
            raise TargetError(f"Host-Key passt nicht! Erwartet {expected}, erhalten {fp}")
        if pkey:
            transport.auth_publickey(cfg["username"], pkey)
        else:
            transport.auth_password(cfg["username"], cfg.get("password") or "")
        return transport, fp

    def test(self, cfg):
        transport, fp = self._connect(cfg)
        transport.close()
        hint = "" if cfg.get("host_fingerprint") else f" – bitte Fingerprint eintragen: {fp}"
        return f"Anmeldung ok{hint}"

    def upload(self, cfg, local_file, remote_dir, filename):
        import paramiko
        transport, _ = self._connect(cfg)
        try:
            sftp = paramiko.SFTPClient.from_transport(transport)
            full = _join(cfg.get("path") or "", remote_dir)
            cur = ""
            for seg in [p for p in full.split("/") if p]:
                cur = f"{cur}/{seg}" if cur else seg
                try:
                    sftp.stat(cur)
                except FileNotFoundError:
                    sftp.mkdir(cur)
            existing = set(sftp.listdir(full or "."))
            name = _unique_name(filename, existing)
            dest = _join(full, name)
            sftp.put(local_file, dest)
            if cfg.get("post_command"):
                ch = transport.open_session()
                ch.exec_command(cfg["post_command"].replace("{file}", dest))
                rc = ch.recv_exit_status()
                if rc != 0:
                    raise TargetError(f"Befehl nach Upload endete mit Code {rc}")
            return dest
        finally:
            transport.close()


# --------------------------------------------------------------------- SMB
class SmbTarget(Target):
    type = "smb"
    category = "netz"
    label = "SMB / Samba / Windows-Freigabe"
    description = "Ablage auf einer SMB2/3-Freigabe (Samba, Windows, NAS)."
    fields = [
        _f("server", "Server", required=True),
        _f("port", "Port", "number", default=445),
        _f("share", "Freigabe", required=True),
        _f("username", "Benutzer", required=True),
        _f("password", "Passwort", "password", secret=True),
        _f("domain", "Domäne (optional)"),
        _f("path", "Basisordner", default="Scans"),
        _f("encrypt", "Verschlüsselung erzwingen (SMB3)", "bool", default=False),
    ]

    def _register(self, cfg):
        import smbclient
        user = cfg["username"]
        if cfg.get("domain"):
            user = f"{cfg['domain']}\\{user}"
        smbclient.register_session(cfg["server"], username=user, password=cfg.get("password") or "",
                                   port=int(cfg.get("port") or 445), encrypt=bool(cfg.get("encrypt")),
                                   connection_timeout=30)
        return smbclient

    def _unc(self, cfg, path=""):
        p = _join(cfg["share"], path).replace("/", "\\")
        return f"\\\\{cfg['server']}\\{p}"

    def test(self, cfg):
        smb = self._register(cfg)
        smb.listdir(self._unc(cfg))
        return "Freigabe erreichbar"

    def upload(self, cfg, local_file, remote_dir, filename):
        smb = self._register(cfg)
        full = _join(cfg.get("path") or "", remote_dir)
        cur = ""
        for seg in [p for p in full.split("/") if p]:
            cur = f"{cur}/{seg}" if cur else seg
            try:
                smb.mkdir(self._unc(cfg, cur))
            except OSError:
                pass  # existiert
        existing = set(smb.listdir(self._unc(cfg, full)))
        name = _unique_name(filename, existing)
        with open(local_file, "rb") as src, smb.open_file(self._unc(cfg, _join(full, name)), mode="wb") as dst:
            shutil.copyfileobj(src, dst, 1024 * 1024)
        return _join(full, name)


# ------------------------------------------------------------------- E-Mail
class EmailTarget(Target):
    type = "email"
    category = "versand"
    label = "E-Mail (SMTP)"
    description = "Versand des PDFs als Anhang. {filename} und {pages} sind im Betreff nutzbar."
    fields = [
        _f("host", "SMTP-Server", required=True),
        _f("port", "Port", "number", default=587),
        _f("security", "Verschlüsselung", "select", default="starttls", options=["starttls", "ssl", "none"]),
        _f("username", "Benutzer"),
        _f("password", "Passwort", "password", secret=True),
        _f("sender", "Absender", required=True),
        _f("recipients", "Empfänger (Komma-getrennt)", required=True),
        _f("subject", "Betreff", default="Scan: {filename}"),
        _f("max_mb", "Max. Anhanggröße (MB)", "number", default=20),
    ]

    def _smtp(self, cfg):
        port = int(cfg.get("port") or 587)
        sec = cfg.get("security", "starttls")
        if sec == "ssl":
            s = smtplib.SMTP_SSL(cfg["host"], port, timeout=30, context=ssl.create_default_context())
        else:
            s = smtplib.SMTP(cfg["host"], port, timeout=30)
            if sec == "starttls":
                s.starttls(context=ssl.create_default_context())
        if cfg.get("username"):
            s.login(cfg["username"], cfg.get("password") or "")
        return s

    def test(self, cfg):
        s = self._smtp(cfg)
        s.noop()
        s.quit()
        return "SMTP-Anmeldung ok"

    def upload(self, cfg, local_file, remote_dir, filename):
        return self._send(cfg, [(local_file, filename)])

    def upload_many(self, cfg, files, remote_dir):
        # Ein Dokument = eine E-Mail mit allen Anhängen
        try:
            loc = self._send(cfg, files)
            return [{"file": n, "ok": True, "location": loc} for _, n in files]
        except Exception as exc:  # noqa: BLE001
            return [{"file": n, "ok": False, "error": f"{type(exc).__name__}: {exc}"} for _, n in files]

    def _send(self, cfg, files):
        size_mb = sum(os.path.getsize(f) for f, _ in files) / 1024 / 1024
        if size_mb > float(cfg.get("max_mb") or 20):
            raise TargetError(f"Anhänge sind {size_mb:.1f} MB groß und überschreiten das Limit")
        first = files[0][1]
        msg = EmailMessage()
        msg["From"] = cfg["sender"]
        msg["To"] = cfg["recipients"]
        msg["Subject"] = (cfg.get("subject") or "Scan: {filename}").replace("{filename}", first)
        msg.set_content("Anbei das gescannte Dokument:\n" + "\n".join(f"- {n}" for _, n in files) + "\n\n-- smart-scan")
        for local, name in files:
            main, sub = mime(name).split("/", 1)
            with open(local, "rb") as fh:
                msg.add_attachment(fh.read(), maintype=main, subtype=sub, filename=name)
        s = self._smtp(cfg)
        s.send_message(msg)
        s.quit()
        return cfg["recipients"]


# ---------------------------------------------------------------- Paperless
class PaperlessTarget(Target):
    type = "paperless"
    category = "dms"
    label = "Paperless-ngx (API)"
    description = "Direkter Upload in Paperless-ngx über die REST-API (post_document)."
    fields = [
        _f("url", "Paperless-URL", required=True, help="z. B. https://paperless.example.de"),
        _f("token", "API-Token", "password", required=True, secret=True),
        _f("tags", "Tag-IDs (Komma-getrennt, optional)"),
        _f("correspondent", "Korrespondent-ID (optional)"),
        _f("document_type", "Dokumenttyp-ID (optional)"),
        _f("verify_tls", "TLS-Zertifikat prüfen", "bool", default=True),
    ]

    def test(self, cfg):
        import requests
        r = requests.get(cfg["url"].rstrip("/") + "/api/", headers={"Authorization": f"Token {cfg['token']}"},
                         verify=bool(cfg.get("verify_tls", True)), timeout=20)
        if r.status_code != 200:
            raise TargetError(f"HTTP {r.status_code}")
        return "API erreichbar, Token gültig"

    def upload_many(self, cfg, files, remote_dir):
        # Paperless erwartet ein Dokument: PDF bevorzugt, sonst TIFF, sonst das erste Bild; TXT/ZIP werden nicht gesendet
        rank = {".pdf": 0, ".tif": 1, ".tiff": 1, ".png": 2, ".jpg": 2, ".jpeg": 2}
        usable = sorted([f for f in files if posixpath.splitext(f[1])[1].lower() in rank],
                        key=lambda f: rank[posixpath.splitext(f[1])[1].lower()])
        out = [{"file": n, "ok": True, "location": "nicht an Paperless gesendet (anderes Format verwendet)"}
               for _, n in files if not usable or n != usable[0][1]]
        if usable:
            local, name = usable[0]
            try:
                out.insert(0, {"file": name, "ok": True, "location": self.upload(cfg, local, remote_dir, name)})
            except Exception as exc:  # noqa: BLE001
                out.insert(0, {"file": name, "ok": False, "error": f"{type(exc).__name__}: {exc}"})
        return out

    def upload(self, cfg, local_file, remote_dir, filename):
        import requests
        data: list[tuple[str, str]] = [("title", posixpath.splitext(filename)[0])]
        for t in [x.strip() for x in (cfg.get("tags") or "").split(",") if x.strip()]:
            data.append(("tags", t))
        if cfg.get("correspondent"):
            data.append(("correspondent", str(cfg["correspondent"])))
        if cfg.get("document_type"):
            data.append(("document_type", str(cfg["document_type"])))
        with open(local_file, "rb") as fh:
            r = requests.post(cfg["url"].rstrip("/") + "/api/documents/post_document/",
                              headers={"Authorization": f"Token {cfg['token']}"}, data=data,
                              files={"document": (filename, fh, mime(filename))},
                              verify=bool(cfg.get("verify_tls", True)), timeout=300)
        if r.status_code not in (200, 202):
            raise TargetError(f"HTTP {r.status_code}: {r.text[:200]}")
        return f"Paperless-Task {r.text.strip()[:60]}"


# ---------------------------------------------------------------------- S3
class S3Target(Target):
    type = "s3"
    category = "cloud"
    label = "S3 / MinIO"
    description = "Ablage in einem S3-kompatiblen Bucket (AWS, MinIO, Garage, …)."
    fields = [
        _f("endpoint", "Endpoint-URL", help="Leer für AWS, sonst z. B. https://minio.example.de"),
        _f("region", "Region", default="us-east-1"),
        _f("bucket", "Bucket", required=True),
        _f("access_key", "Access Key", required=True),
        _f("secret_key", "Secret Key", "password", required=True, secret=True),
        _f("path", "Präfix", default="scans"),
    ]

    def _client(self, cfg):
        import boto3
        return boto3.client("s3", endpoint_url=cfg.get("endpoint") or None, region_name=cfg.get("region") or None,
                            aws_access_key_id=cfg["access_key"], aws_secret_access_key=cfg["secret_key"])

    def test(self, cfg):
        self._client(cfg).head_bucket(Bucket=cfg["bucket"])
        return "Bucket erreichbar"

    def upload(self, cfg, local_file, remote_dir, filename):
        key = _join(cfg.get("path") or "", remote_dir, filename)
        self._client(cfg).upload_file(local_file, cfg["bucket"], key, ExtraArgs={"ContentType": mime(filename)})
        return f"s3://{cfg['bucket']}/{key}"


# ----------------------------------------------------------------- Webhook
class WebhookTarget(Target):
    type = "webhook"
    category = "versand"
    label = "HTTP-Webhook"
    description = "POST als multipart/form-data (Feld 'file' + 'metadata' als JSON) an eine eigene URL, z. B. n8n oder Node-RED."
    fields = [
        _f("url", "URL", required=True),
        _f("auth_header", "Authorization-Header (optional)", "password", secret=True, help="z. B. Bearer abc123"),
        _f("verify_tls", "TLS-Zertifikat prüfen", "bool", default=True),
    ]

    def test(self, cfg):
        import requests
        r = requests.request("OPTIONS", cfg["url"], timeout=15, verify=bool(cfg.get("verify_tls", True)),
                             headers=self._headers(cfg))
        return f"URL erreichbar (HTTP {r.status_code})"

    def _headers(self, cfg):
        return {"Authorization": cfg["auth_header"]} if cfg.get("auth_header") else {}

    def upload(self, cfg, local_file, remote_dir, filename):
        import requests
        meta = {"filename": filename, "folder": remote_dir}
        with open(local_file, "rb") as fh:
            r = requests.post(cfg["url"], files={"file": (filename, fh, mime(filename))},
                              data={"metadata": json.dumps(meta)}, headers=self._headers(cfg),
                              timeout=300, verify=bool(cfg.get("verify_tls", True)))
        if r.status_code >= 300:
            raise TargetError(f"HTTP {r.status_code}")
        return f"HTTP {r.status_code}"


TARGETS: dict[str, Target] = {t.type: t for t in (
    LocalTarget(), WebDavTarget(), FtpTarget(), SftpTarget(), SmbTarget(),
    EmailTarget(), PaperlessTarget(), S3Target(), WebhookTarget())}


def schema() -> list[dict[str, Any]]:
    order = {c["key"]: i for i, c in enumerate(CATEGORIES)}
    cat = {c["key"]: c for c in CATEGORIES}
    return [{"type": t.type, "label": t.label, "category": t.category, "category_label": cat[t.category]["label"],
             "category_icon": cat[t.category]["icon"], "category_color": cat[t.category]["color"],
             "category_order": order[t.category], "description": t.description, "fields": t.fields}
            for t in sorted(TARGETS.values(), key=lambda t: (order.get(t.category, 99), t.label.lower()))]


def secret_fields(target_type: str) -> set[str]:
    t = TARGETS.get(target_type)
    return {f["name"] for f in t.fields if f.get("secret")} if t else set()


def get(target_type: str) -> Target:
    if target_type not in TARGETS:
        raise TargetError(f"Unbekannter Zieltyp {target_type}")
    return TARGETS[target_type]

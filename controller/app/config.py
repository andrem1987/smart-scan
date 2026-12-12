import os
import secrets


def _env(name, default=None):
    v = os.environ.get(name)
    return v if v not in (None, "") else default


DATA_DIR = _env("DATA_DIR", "/data")
DB_URL = _env("DATABASE_URL", f"sqlite:///{DATA_DIR}/smartscan.db")
SECRET_KEY = _env("SECRET_KEY") or ""
NODE_TOKEN = _env("NODE_TOKEN") or ""
# Optional getrennte Tokens: Ein Processor im Internet kennt dann nur WORKER_TOKEN und kann sich
# nicht als Agent ausgeben (und umgekehrt). Ohne Angabe gilt für beide NODE_TOKEN.
AGENT_TOKEN = _env("AGENT_TOKEN") or ""
WORKER_TOKEN = _env("WORKER_TOKEN") or ""
ADMIN_USER = _env("ADMIN_USER", "admin")
ADMIN_PASSWORD = _env("ADMIN_PASSWORD", "")
AUTH_DISABLED = _env("AUTH_DISABLED", "false").lower() in ("1", "true", "yes")
RETENTION_DAYS = int(_env("RETENTION_DAYS", "14"))
NODE_OFFLINE_AFTER = int(_env("NODE_OFFLINE_AFTER", "20"))
PENDING_SCAN_TIMEOUT = int(_env("PENDING_SCAN_TIMEOUT", "120"))
STALE_PROCESSING_MINUTES = int(_env("STALE_PROCESSING_MINUTES", "30"))
# Logs von Agents/Processoren: Aufbewahrung in Tagen und Höchstgröße je Gerät
LOG_RETENTION_DAYS = max(1, int(_env("LOG_RETENTION_DAYS", "30")))
LOG_MAX_MB = max(1, int(_env("LOG_MAX_MB", "5")))
# Processor-Priorität: so lange (s) wartet ein Job auf einen freien, höher priorisierten Processor
PROCESSOR_PRIORITY_WAIT = max(0, int(_env("PROCESSOR_PRIORITY_WAIT", "15")))
DELIVERY_WORKERS = max(1, int(_env("DELIVERY_WORKERS", "2")))   # parallele Ablagen (Jobs)
DELIVERY_RETRIES = max(1, int(_env("DELIVERY_RETRIES", "3")))   # Versuche je Datei und Ziel


def ensure_secrets():
    """Fehlende Secrets einmalig erzeugen und im Datenverzeichnis ablegen."""
    global SECRET_KEY, NODE_TOKEN, ADMIN_PASSWORD
    os.makedirs(DATA_DIR, exist_ok=True)
    path = os.path.join(DATA_DIR, "secrets.env")
    stored = {}
    if os.path.exists(path):
        for line in open(path):
            if "=" in line:
                k, v = line.strip().split("=", 1)
                stored[k] = v
    changed = False
    for key in ("SECRET_KEY", "NODE_TOKEN", "ADMIN_PASSWORD"):
        if globals()[key]:
            continue
        if key not in stored:
            stored[key] = secrets.token_urlsafe(24 if key != "ADMIN_PASSWORD" else 12)
            changed = True
        globals()[key] = stored[key]
    if changed:
        with open(path, "w") as fh:
            for k, v in stored.items():
                fh.write(f"{k}={v}\n")
        os.chmod(path, 0o600)
        print(f"[smart-scan] Fehlende Secrets wurden erzeugt und in {path} gespeichert.", flush=True)
    global AGENT_TOKEN, WORKER_TOKEN
    AGENT_TOKEN = AGENT_TOKEN or NODE_TOKEN
    WORKER_TOKEN = WORKER_TOKEN or NODE_TOKEN

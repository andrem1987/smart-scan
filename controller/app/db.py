from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, create_engine, event)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from . import config


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Node(Base):
    """Agent (Scanner-Host) oder Worker (Processor)."""
    __tablename__ = "nodes"
    id: Mapped[str] = mapped_column(String(120), primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))
    name: Mapped[str] = mapped_column(String(120))
    version: Mapped[str] = mapped_column(String(20), default="")
    hostname: Mapped[str] = mapped_column(String(120), default="")
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    info: Mapped[dict] = mapped_column(JSON, default=dict)


class Scanner(Base):
    __tablename__ = "scanners"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    agent_id: Mapped[str] = mapped_column(String(120))
    device: Mapped[str] = mapped_column(String(255))
    vendor: Mapped[str] = mapped_column(String(80), default="")
    model: Mapped[str] = mapped_column(String(120), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    buttons: Mapped[list] = mapped_column(JSON, default=list)          # [{button, function, profile_id}]
    paper_trigger: Mapped[dict] = mapped_column(JSON, default=dict)    # {enabled, profile_id, delay_s}
    overrides: Mapped[dict] = mapped_column(JSON, default=dict)        # {device_options: {...}}
    default_profile_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(120), unique=True)
    display_name: Mapped[str] = mapped_column(String(120), default="")
    email: Mapped[str] = mapped_column(String(200), default="")
    role: Mapped[str] = mapped_column(String(10), default="user")          # user | admin
    password_hash: Mapped[str] = mapped_column(String(255), default="")     # leer = nur OIDC/Passkey
    totp_secret: Mapped[str] = mapped_column(String(255), default="")       # verschlüsselt
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    recovery_codes: Mapped[list] = mapped_column(JSON, default=list)        # Hashes
    oidc_sub: Mapped[str] = mapped_column(String(255), default="")
    oidc_issuer: Mapped[str] = mapped_column(String(255), default="")
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)
    session_version: Mapped[int] = mapped_column(Integer, default=1)        # erhöhen = alle Sitzungen beenden
    scanner_ids: Mapped[list | None] = mapped_column(JSON, nullable=True, default=None)   # None = alle Scanner
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_login: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_login_method: Mapped[str] = mapped_column(String(20), default="")


class ApiKey(Base):
    """API-Schlüssel eines Benutzers – nur lesender Zugriff auf /api/v1 (Smart Home, Skripte).
    Gespeichert wird nur der SHA-256-Hash; der Schlüssel selbst wird einmal beim Erzeugen angezeigt."""
    __tablename__ = "api_keys"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(120), default="API-Schlüssel")
    prefix: Mapped[str] = mapped_column(String(16), default="")             # zum Wiedererkennen, z. B. „ssk_Ab3x“
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_used: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_ip: Mapped[str] = mapped_column(String(64), default="")


class Passkey(Base):
    __tablename__ = "passkeys"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    credential_id: Mapped[str] = mapped_column(String(512), unique=True)    # base64url
    public_key: Mapped[str] = mapped_column(Text)                           # base64url
    sign_count: Mapped[int] = mapped_column(Integer, default=0)
    name: Mapped[str] = mapped_column(String(120), default="Passkey")
    transports: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_used: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Integration(Base):
    """Verbindung eines Benutzers zu einem anderen System (z. B. Paperless-ngx) – siehe app/integrations."""
    __tablename__ = "integrations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(120))
    config: Mapped[dict] = mapped_column(JSON, default=dict)                # Secrets verschlüsselt
    objects: Mapped[dict] = mapped_column(JSON, default=dict)               # importierte Objekte je Art
    meta: Mapped[dict] = mapped_column(JSON, default=dict)                  # Infos über das Gegenüber
    status: Mapped[str] = mapped_column(String(20), default="")             # ok | error
    error: Mapped[str] = mapped_column(Text, default="")
    synced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Profile(Base):
    __tablename__ = "profiles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    scanner_ids: Mapped[list] = mapped_column(JSON, default=list)      # leer = für alle Scanner
    kind: Mapped[str] = mapped_column(String(20), default="standard")  # standard | integration
    integration_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    owner_id: Mapped[int | None] = mapped_column(Integer, nullable=True)   # Integrationsprofile gehören einem Benutzer
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Target(Base):
    __tablename__ = "targets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    type: Mapped[str] = mapped_column(String(30))
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    owner_id: Mapped[int | None] = mapped_column(Integer, nullable=True)   # None = gemeinsam (Admin); sonst eigenes Ziel


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    scanner_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    profile_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    scanner_name: Mapped[str] = mapped_column(String(120), default="")
    profile_name: Mapped[str] = mapped_column(String(120), default="")
    source: Mapped[str] = mapped_column(String(30), default="web")
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)   # wer den Scan gestartet hat (Tasten: leer)
    trigger: Mapped[dict] = mapped_column(JSON, default=dict)
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    state: Mapped[str] = mapped_column(String(20), default="pending")
    step: Mapped[str] = mapped_column(String(30), default="")
    percent: Mapped[float] = mapped_column(Float, default=0)
    message: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    pages_kept: Mapped[int] = mapped_column(Integer, default=0)
    worker: Mapped[str] = mapped_column(String(120), default="")
    scan_info: Mapped[dict] = mapped_column(JSON, default=dict)        # Befehl, Optionen, Agent-Version …
    analysis: Mapped[dict] = mapped_column(JSON, default=dict)
    documents: Mapped[list] = mapped_column(JSON, default=list)
    deliveries: Mapped[list] = mapped_column(JSON, default=list)
    files_purged: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    pages: Mapped[list["Page"]] = relationship(back_populates="job", cascade="all, delete-orphan",
                                               order_by="Page.index")
    events: Mapped[list["JobEvent"]] = relationship(back_populates="job", cascade="all, delete-orphan",
                                                    order_by="JobEvent.id")


class Page(Base):
    __tablename__ = "pages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    index: Mapped[int] = mapped_column(Integer)
    side: Mapped[str] = mapped_column(String(10), default="front")
    sheet: Mapped[int] = mapped_column(Integer, default=0)
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(50), default="image/png")
    override: Mapped[str | None] = mapped_column(String(10), nullable=True)   # keep | remove
    # Beim Prüfen vor dem Ablegen von Hand festgelegt
    rotate: Mapped[int] = mapped_column(Integer, default=0)                   # 0 | 90 | 180 | 270 (im Uhrzeigersinn)
    position: Mapped[int | None] = mapped_column(Integer, nullable=True)      # Reihenfolge (None = wie gescannt)
    split_before: Mapped[bool | None] = mapped_column(Boolean, nullable=True)  # neues Dokument ab dieser Seite
    feedback: Mapped[dict] = mapped_column(JSON, default=dict)                # nicht mehr genutzt (früheres Debug-Feedback)
    analysis: Mapped[dict] = mapped_column(JSON, default=dict)
    job: Mapped[Job] = relationship(back_populates="pages")


class JobEvent(Base):
    __tablename__ = "job_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"))
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    level: Mapped[str] = mapped_column(String(10), default="info")
    step: Mapped[str] = mapped_column(String(30), default="")
    message: Mapped[str] = mapped_column(Text, default="")
    job: Mapped[Job] = relationship(back_populates="events")


class JobStat(Base):
    """Dauerhafte Statistik je Job – bleibt erhalten, wenn der Job gelöscht wird (Statistik-Kachel).
    Wird bei jedem Abschluss eines Jobs geschrieben bzw. aktualisiert (z. B. nach „Neu verarbeiten“)."""
    __tablename__ = "job_stats"
    job_id: Mapped[str] = mapped_column(String(36), primary_key=True)   # bewusst ohne Fremdschlüssel
    created_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    state: Mapped[str] = mapped_column(String(20), default="")
    source: Mapped[str] = mapped_column(String(30), default="")
    scanner_name: Mapped[str] = mapped_column(String(120), default="")
    profile_name: Mapped[str] = mapped_column(String(120), default="")
    worker: Mapped[str] = mapped_column(String(120), default="")
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    pages_kept: Mapped[int] = mapped_column(Integer, default=0)
    documents: Mapped[int] = mapped_column(Integer, default=0)
    runs: Mapped[int] = mapped_column(Integer, default=1)               # Anzahl Abschlüsse (Neu verarbeiten)


class KV(Base):
    __tablename__ = "kv"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


engine = None
SessionLocal = None


def init():
    global engine, SessionLocal
    connect_args = {"check_same_thread": False, "timeout": 30} if config.DB_URL.startswith("sqlite") else {}
    engine = create_engine(config.DB_URL, connect_args=connect_args, pool_pre_ping=True)
    if config.DB_URL.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _pragma(conn, _):
            cur = conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    Base.metadata.create_all(engine)
    _add_missing_columns()


def _add_missing_columns():
    """Einfache Migration: neue Spalten bestehender Tabellen anlegen (ALTER TABLE … ADD COLUMN)."""
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                ddl = f'ALTER TABLE {table.name} ADD COLUMN {col.name} {col.type.compile(engine.dialect)}'
                d = col.default.arg if col.default is not None and not callable(col.default.arg) else None
                if isinstance(d, bool):
                    ddl += f" DEFAULT {int(d)}"
                elif isinstance(d, (int, float)):
                    ddl += f" DEFAULT {d}"
                elif isinstance(d, str):
                    ddl += " DEFAULT '" + d.replace("'", "''") + "'"
                conn.execute(text(ddl))
                print(f"[smart-scan] Datenbank: Spalte {table.name}.{col.name} ergänzt", flush=True)


def get_session():
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def bump_config_version(s) -> int:
    kv = s.get(KV, "config_version") or KV(key="config_version", value="0")
    kv.value = str(int(kv.value or 0) + 1)
    s.merge(kv)
    return int(kv.value)


def config_version(s) -> int:
    kv = s.get(KV, "config_version")
    return int(kv.value) if kv else 0

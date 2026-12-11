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


class Profile(Base):
    __tablename__ = "profiles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")
    settings: Mapped[dict] = mapped_column(JSON, default=dict)
    scanner_ids: Mapped[list] = mapped_column(JSON, default=list)      # leer = für alle Scanner
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Target(Base):
    __tablename__ = "targets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    type: Mapped[str] = mapped_column(String(30))
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    scanner_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    profile_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    scanner_name: Mapped[str] = mapped_column(String(120), default="")
    profile_name: Mapped[str] = mapped_column(String(120), default="")
    source: Mapped[str] = mapped_column(String(30), default="web")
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
    feedback: Mapped[dict] = mapped_column(JSON, default=dict)                # {expected, note, at}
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
    migrate()


def migrate():
    """Einmalige Datenumstellungen (je Schritt per KV-Eintrag gemerkt)."""
    import copy
    s = SessionLocal()
    try:
        # 2026-12: buffermode=On ließ kurz nach dem Scan eingelegte Blätter in den laufenden
        # Scan rutschen → in bestehenden Profilen und Scanner-Overrides auf Off umstellen.
        # Nur einmal, damit ein danach bewusst gesetztes „On“ erhalten bleibt.
        key = "migration:buffermode_off"
        if not s.get(KV, key):
            changed = 0
            for p in s.query(Profile):
                st = copy.deepcopy(p.settings or {})
                dev = (st.get("scan") or {}).get("device_options") or {}
                if str(dev.get("buffermode", "")).lower() == "on":
                    dev["buffermode"] = "Off"
                    p.settings = st
                    changed += 1
            for sc in s.query(Scanner):
                ov = copy.deepcopy(sc.overrides or {})
                dev = ov.get("device_options") or {}
                if str(dev.get("buffermode", "")).lower() == "on":
                    dev["buffermode"] = "Off"
                    sc.overrides = ov
                    changed += 1
            s.add(KV(key=key, value=str(changed)))
            if changed:
                bump_config_version(s)
                print(f"[smart-scan] buffermode in {changed} Profil(en)/Scanner(n) auf Off umgestellt", flush=True)
            s.commit()
    finally:
        s.close()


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

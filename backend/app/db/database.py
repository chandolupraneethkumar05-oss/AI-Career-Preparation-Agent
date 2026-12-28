"""
Database Engine & Session Management
AI Career Preparation Agent
"""

import logging
import os
import sqlite3
from pathlib import Path
from typing import Generator

from sqlalchemy import create_engine, event, inspect as sa_inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import declarative_base, sessionmaker, Session

from ..core.config import is_runtime_production, normalize_database_url, settings

logger = logging.getLogger("db")


def _build_engine():
    db_url = normalize_database_url(settings.DATABASE_URL)
    is_sqlite = "sqlite" in db_url
    kwargs: dict = {
        "pool_pre_ping": True,
    }
    if is_sqlite:
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    else:
        kwargs["pool_size"] = settings.DB_POOL_SIZE
        kwargs["max_overflow"] = settings.DB_MAX_OVERFLOW
        kwargs["pool_recycle"] = settings.DB_POOL_RECYCLE_SECONDS
    return create_engine(db_url, **kwargs)


engine = _build_engine()


@event.listens_for(Engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    """
    Ensures SQLite foreign key constraints, busy timeout, and optional WAL mode are active.
    Runs ONLY for SQLite database connections, preserving compatibility with PostgreSQL.
    """
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            if settings.SQLITE_ENABLE_WAL:
                # Only enable WAL on file-backed SQLite connections (skip :memory:)
                db_list = cursor.execute("PRAGMA database_list").fetchall()
                main_file = next((row[2] for row in db_list if row[1] == "main"), "")
                if main_file:
                    try:
                        cursor.execute("PRAGMA journal_mode=WAL")
                    except sqlite3.OperationalError:
                        pass
        finally:
            cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


def get_db() -> Generator[Session, None, None]:
    """
    FastAPI dependency yielding an isolated SQLAlchemy database session.
    Guarantees rollback on unhandled error and session teardown on request conclusion.
    """
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def verify_db_connection(target_engine: Engine = engine) -> None:
    """Executes a lightweight liveness query; raises if database is unavailable."""
    with target_engine.connect() as conn:
        conn.execute(text("SELECT 1"))


def run_alembic_upgrade(target_url: str | None = None) -> None:
    """Runs authoritative Alembic migrations to head."""
    from alembic import command
    from alembic.config import Config

    backend_dir = Path(__file__).resolve().parent.parent.parent
    alembic_ini = backend_dir / "alembic.ini"
    alembic_dir = backend_dir / "alembic"
    cfg = Config(str(alembic_ini))
    cfg.set_main_option("script_location", str(alembic_dir))
    cfg.set_main_option("sqlalchemy.url", normalize_database_url(target_url or settings.DATABASE_URL))
    command.upgrade(cfg, "head")


def stamp_alembic_head(target_url: str | None = None) -> None:
    """Stamps a freshly created database at Alembic head revision."""
    from alembic import command
    from alembic.config import Config

    backend_dir = Path(__file__).resolve().parent.parent.parent
    alembic_ini = backend_dir / "alembic.ini"
    alembic_dir = backend_dir / "alembic"
    cfg = Config(str(alembic_ini))
    cfg.set_main_option("script_location", str(alembic_dir))
    cfg.set_main_option("sqlalchemy.url", normalize_database_url(target_url or settings.DATABASE_URL))
    command.stamp(cfg, "head")


def init_db() -> None:
    """
    Validates database connectivity and initializes schema.
    - Fails loudly (raises) if the database cannot be reached or initialized.
    - Alembic is the authoritative schema migration mechanism (no inline manual ALTER TABLE hacks).
    - In production with AUTO_RUN_ALEMBIC=true:
      * Fresh empty databases (e.g. Render ephemeral disk) bootstrap via create_all() + stamp head.
      * Existing databases run `alembic upgrade head`.
    - In local development/test: creates missing tables for fresh databases when Alembic auto-run is off.
    - In production with AUTO_RUN_ALEMBIC=false: fails closed if core schema is missing.
    """
    from . import models  # noqa: F401 Ensure all ORM models are registered on Base.metadata

    if settings.DATABASE_URL.startswith("sqlite:///"):
        db_path_str = settings.DATABASE_URL.replace("sqlite:///", "", 1)
        if db_path_str and db_path_str != ":memory:":
            Path(db_path_str).parent.mkdir(parents=True, exist_ok=True)

    # 1. Verify database connectivity immediately (fail closed)
    verify_db_connection(engine)

    # 2. Apply authoritative Alembic migrations when explicitly configured
    if settings.AUTO_RUN_ALEMBIC:
        has_users = sa_inspect(engine).has_table("users")
        if not has_users:
            logger.info("Fresh empty database detected; creating schema from ORM metadata and stamping Alembic head...")
            Base.metadata.create_all(bind=engine)
            stamp_alembic_head(settings.DATABASE_URL)
        else:
            logger.info("Running authoritative Alembic migrations (upgrade head)...")
            run_alembic_upgrade(settings.DATABASE_URL)
    elif not is_runtime_production():
        Base.metadata.create_all(bind=engine)
    else:
        # In production without AUTO_RUN_ALEMBIC, confirm core schema exists (fail closed)
        with engine.connect() as conn:
            conn.execute(text("SELECT 1 FROM users LIMIT 1"))

    # 3. Seed core skill taxonomy (and demo seed data ONLY if explicitly enabled in non-production)
    db = SessionLocal()
    try:
        models.seed_initial_data(db)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    logger.info("Database initialization verified successfully.")

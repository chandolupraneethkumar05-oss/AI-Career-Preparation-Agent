import os
import sys
from logging.config import fileConfig

from sqlalchemy import engine_from_config
from sqlalchemy import pool

from alembic import context

# Ensure backend root is in sys.path
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if backend_dir not in sys.path:
    sys.path.insert(0, backend_dir)

from app.core.config import normalize_database_url, settings
from app.db.database import Base
from app.db import models  # noqa: F401

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Respect explicit sqlalchemy.url override from callers/tests, else default to settings.DATABASE_URL
_configured_url = config.get_main_option("sqlalchemy.url")
_placeholder_urls = {"driver://user:pass@localhost/dbname", "", None}
if _configured_url in _placeholder_urls:
    config.set_main_option("sqlalchemy.url", normalize_database_url(settings.DATABASE_URL))
else:
    config.set_main_option("sqlalchemy.url", normalize_database_url(_configured_url))

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url") or ""
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=url.startswith("sqlite"),
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    configuration = config.get_section(config.config_ini_section, {})
    effective_url = config.get_main_option("sqlalchemy.url")
    if effective_url in _placeholder_urls:
        effective_url = settings.DATABASE_URL
    configuration["sqlalchemy.url"] = normalize_database_url(effective_url)
    connectable = engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        is_sqlite = connection.dialect.name == "sqlite"
        if is_sqlite:
            connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
            connection.commit()
        try:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                render_as_batch=is_sqlite,
            )

            with context.begin_transaction():
                context.run_migrations()
            if connection.in_transaction():
                connection.commit()
        finally:
            if is_sqlite:
                connection.exec_driver_sql("PRAGMA foreign_keys=ON")
                if connection.in_transaction():
                    connection.commit()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

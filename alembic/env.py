"""Alembic environment. Reads DB URL from $REVERSE_QUANT_DB_URL.

Run migrations:
    REVERSE_QUANT_DB_URL=postgresql+psycopg://user:pass@host/db alembic upgrade head

Generate the next migration from current model state:
    REVERSE_QUANT_DB_URL=... alembic revision --autogenerate -m "your message"
"""

from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from reverse_quant.storage.models import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Resolve URL from env at runtime so secrets stay out of alembic.ini
url = os.environ.get("REVERSE_QUANT_DB_URL") or config.get_main_option("sqlalchemy.url")
if not url:
    raise RuntimeError(
        "Set REVERSE_QUANT_DB_URL (recommended) or sqlalchemy.url in alembic.ini"
    )
config.set_main_option("sqlalchemy.url", url)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

"""Alembic environment: the DSN and the schema come from the environment."""

from __future__ import annotations

import os
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import crm.models  # noqa: E402,F401  (registers every table on the metadata)
from crm.db import (  # noqa: E402
    Base,
    MASKED_DSN,
    SCHEMA_ENV_VAR,
    URL_ENV_VAR,
    make_engine,
)

config = context.config
if config.config_file_name is not None:
    try:
        fileConfig(config.config_file_name)
    except Exception:  # pragma: no cover - logging config is optional
        pass

target_metadata = Base.metadata


def target_schema() -> str | None:
    """Isolated schema for this run, or the connection default when unset.

    An explicit ``config.attributes["schema"]`` (set by a caller such as the
    test harness) wins over ``PG16_SCHEMA``: the attribute describes this very
    connection, while the environment variable only describes the CLI default.
    Letting the variable win would make a migrated test schema look unversioned.
    """
    attr = config.attributes.get("schema")
    if attr:
        return str(attr)
    schema = os.environ.get(SCHEMA_ENV_VAR, "").strip()
    return schema or None


def include_name(name: str, type_: str, parent_names: dict) -> bool:
    """Keep autogenerate inside our own schema and out of Alembic's bookkeeping."""
    if type_ == "schema":
        # None means the connection default, which is the isolated schema itself.
        allowed = target_schema()
        return name is None or allowed is None or name == allowed
    if type_ == "table" and name == "alembic_version":
        # Alembic's own version table is bookkeeping, never part of the model.
        return False
    return True


def run_migrations_offline() -> None:
    """Emit SQL without a connection (used by ``alembic upgrade head --sql``)."""
    url = os.environ.get(URL_ENV_VAR, "").strip() or config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        version_table_schema=target_schema(),
        compare_type=True,
        include_schemas=target_schema() is not None,
        include_name=include_name,
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection) -> None:
    """Run the migration steps on an existing connection."""
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_schemas=False,
        version_table_schema=target_schema(),
        compare_type=True,
        include_name=include_name,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run against a live PostgreSQL 16 database."""
    connection = config.attributes.get("connection")
    if connection is not None:
        do_run_migrations(connection)
        return
    engine = make_engine(config.get_main_option("sqlalchemy.url") or None, target_schema())
    try:
        with engine.connect() as live:
            do_run_migrations(live)
            live.commit()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

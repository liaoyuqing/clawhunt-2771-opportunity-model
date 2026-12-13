"""Database plumbing shared by the models, the migration environment and the tests."""

from __future__ import annotations

import os
from typing import Any

from sqlalchemy import MetaData, create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session

# Deterministic constraint and index names, so the migration and the metadata
# always agree and a schema diff stays empty.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

URL_ENV_VAR = "PG16_URL"
SCHEMA_ENV_VAR = "PG16_SCHEMA"

# Deliberately opaque: no user, password, host, port or database name.
MASKED_DSN = "postgresql+psycopg://***@***:5433/***"


class Base(DeclarativeBase):
    """Declarative base with the project naming convention."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def database_url() -> str:
    """Read the PostgreSQL 16 DSN from the environment (never from a file)."""
    url = os.environ.get(URL_ENV_VAR, "").strip()
    if not url:
        raise RuntimeError(
            f"{URL_ENV_VAR} is not set; point it at a PostgreSQL 16 database "
            f"(for example {MASKED_DSN}) to run the migrations or the tests."
        )
    return url


def mask_dsn(dsn: str) -> str:
    """Return a log-safe stand-in for a DSN, dropping user, password, host, port and db."""
    del dsn
    return MASKED_DSN


def make_engine(dsn: str | None = None, schema: str | None = None) -> Engine:
    """Build an engine, optionally pinned to an isolated schema via search_path."""
    url = dsn or database_url()
    connect_args: dict[str, Any] = {}
    if schema:
        # Only the isolated schema is on the path: the hosting database may be
        # shared, and anything visible to Alembic's autogenerate would show up as
        # a spurious "removed table" diff.
        connect_args["options"] = f"-csearch_path={schema}"
    return create_engine(url, connect_args=connect_args, pool_pre_ping=True, future=True)


def make_session(engine: Engine) -> Session:
    """Session factory used by scripts and tests."""
    return Session(bind=engine, expire_on_commit=False)

"""Database plumbing shared by the models, the migration environment and the tests."""

from __future__ import annotations

import os

from sqlalchemy import MetaData, create_engine, event
from sqlalchemy.engine import Connection, Engine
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


def pin_search_path(connection: Connection, schema: str) -> str:
    """Pin the connection's current transaction to *schema* and prove it took effect.

    The statement is issued as explicit SQL inside the transaction instead of a
    libpq ``options='-csearch_path=...'`` connect argument: some driver builds do
    not forward ``options``, which silently leaves sessions in ``public``.
    ``SET LOCAL`` ends with the transaction, so a pooled connection never leaks
    the schema into a later checkout.  The follow-up ``SELECT current_schema()``
    turns a missing or unusable schema into a loud error rather than a quiet
    empty result set.  Returns the verified schema name.
    """
    quoted = connection.dialect.identifier_preparer.quote(schema)
    connection.exec_driver_sql(f"SET LOCAL search_path TO {quoted}")
    actual = connection.exec_driver_sql("SELECT current_schema()").scalar_one()
    if actual != schema:
        raise RuntimeError(
            f"search_path pin failed for this transaction: expected "
            f"current_schema() = {schema!r}, got {actual!r}; refusing to continue "
            "against an unexpected schema"
        )
    return actual


def make_engine(dsn: str | None = None, schema: str | None = None) -> Engine:
    """Build an engine, optionally pinned to an isolated schema.

    When *schema* is given, every new transaction on the engine -
    ``engine.begin()``, the implicit begin of ``engine.connect()`` / ``Session``,
    and Alembic's online migration connection - first runs
    ``SET LOCAL search_path TO "<schema>"`` and checks ``current_schema()``.
    Only the isolated schema is on the path: the hosting database may be shared,
    and anything visible to Alembic's autogenerate would show up as a spurious
    "removed table" diff.
    """
    url = dsn or database_url()
    engine = create_engine(url, pool_pre_ping=True, future=True)
    if schema:
        def _pin_search_path(conn: Connection) -> None:
            pin_search_path(conn, schema)

        event.listen(engine, "begin", _pin_search_path)
    return engine


def make_session(engine: Engine) -> Session:
    """Session factory used by scripts and tests."""
    return Session(bind=engine, expire_on_commit=False)

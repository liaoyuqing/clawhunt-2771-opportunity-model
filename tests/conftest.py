"""Fixtures: every test runs Alembic against its own throw-away schema."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def pg_url() -> str:
    """Live PostgreSQL 16 DSN from the environment; the suite never guesses one."""
    url = os.environ.get("PG16_URL", "").strip()
    if not url:
        pytest.skip("PG16_URL is not set: these tests need a live PostgreSQL 16 database")
    return url


class MigrationHarness:
    """Alembic runner bound to one isolated schema of a live database."""

    def __init__(self, url: str, schema: str) -> None:
        self.url = url
        self.schema = schema
        self.engine: Engine = create_engine(
            url, connect_args={"options": f"-csearch_path={schema}"}
        )

    def config(self) -> Config:
        """Fresh Alembic config; the DSN and the schema travel as attributes."""
        cfg = Config(str(REPO_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(REPO_ROOT / "crm" / "migrations"))
        # configparser treats '%' as interpolation: escape it, the DSN may contain one.
        cfg.set_main_option("sqlalchemy.url", self.url.replace("%", "%%"))
        cfg.attributes["schema"] = self.schema
        return cfg

    def upgrade(self, revision: str = "head") -> None:
        """Run the migrations forward on the harness connection."""
        with self.engine.begin() as conn:
            cfg = self.config()
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, revision)

    def downgrade(self, revision: str = "base") -> None:
        """Run the migrations backward on the harness connection."""
        with self.engine.begin() as conn:
            cfg = self.config()
            cfg.attributes["connection"] = conn
            command.downgrade(cfg, revision)

    def check(self) -> None:
        """Raise when autogenerate would emit anything (schema drift)."""
        with self.engine.begin() as conn:
            cfg = self.config()
            cfg.attributes["connection"] = conn
            command.check(cfg)

    def revision(self) -> str | None:
        """Current alembic revision of this schema, or None when unversioned."""
        with self.engine.connect() as conn:
            try:
                return conn.execute(
                    text(f'SELECT version_num FROM "{self.schema}".alembic_version')
                ).scalar()
            except Exception:
                return None

    def tables(self) -> set[str]:
        """Tables that live in the isolated schema."""
        with self.engine.connect() as conn:
            rows = conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = current_schema()")
            ).scalars()
            return set(rows)

    def columns(self, table: str) -> dict[str, dict]:
        """Column metadata for one table, keyed by column name."""
        with self.engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT column_name, data_type, udt_name, is_nullable,
                           character_maximum_length, numeric_precision, numeric_scale
                    FROM information_schema.columns
                    WHERE table_schema = current_schema() AND table_name = :table
                    ORDER BY ordinal_position
                    """
                ),
                {"table": table},
            ).mappings()
            return {row["column_name"]: dict(row) for row in rows}


@pytest.fixture()
def harness(pg_url: str) -> Iterator[MigrationHarness]:
    """One empty schema per test, dropped afterwards (never touches public)."""
    schema = f"ch2771_{uuid.uuid4().hex[:10]}"
    admin = create_engine(pg_url)
    with admin.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    admin.dispose()
    runner = MigrationHarness(pg_url, schema)
    try:
        yield runner
    finally:
        runner.engine.dispose()
        cleanup = create_engine(pg_url)
        with cleanup.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        cleanup.dispose()


@pytest.fixture()
def migrated(harness: MigrationHarness) -> MigrationHarness:
    """Schema already migrated to head."""
    harness.upgrade("head")
    return harness


@pytest.fixture()
def session(migrated: MigrationHarness) -> Iterator[Session]:
    """ORM session bound to the migrated schema."""
    with Session(migrated.engine) as orm_session:
        yield orm_session

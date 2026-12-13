"""Print the migrated schema: columns, checks, indexes and foreign keys.

Usage:

    PG16_URL=<dsn> python scripts/inspect_schema.py

Creates PG16_SCHEMA (default ch2771_inspect), migrates it to head, prints the
catalog, and drops the schema again.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from crm.db import MASKED_DSN, database_url, make_engine  # noqa: E402

SCHEMA = os.environ.get("PG16_SCHEMA", "ch2771_inspect").strip() or "ch2771_inspect"


def banner(title: str) -> None:
    """Print a section header into the evidence log."""
    print()
    print("=" * 78)
    print(title)
    print("=" * 78)


def main() -> int:
    """Inspect the migrated schema and return a shell exit code."""
    url = database_url()
    print(f"DSN    : {MASKED_DSN}")
    print(f"schema : {SCHEMA}")

    admin = make_engine(url)
    with admin.begin() as conn:
        conn.execute(text(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE'))
        conn.execute(text(f'CREATE SCHEMA "{SCHEMA}"'))
    admin.dispose()

    engine = make_engine(url, SCHEMA)
    try:
        cfg = Config(str(REPO_ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(REPO_ROOT / "crm" / "migrations"))
        # configparser interpolation: a DSN may contain '%'.
        cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
        cfg.attributes["schema"] = SCHEMA
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            command.upgrade(cfg, "head")

        banner("database and extensions")
        with engine.connect() as conn:
            for query in (
                "SELECT version()",
                "SELECT current_database(), current_schema()",
                "SELECT extname, extversion FROM pg_extension ORDER BY extname",
                "SELECT version_num FROM alembic_version",
            ):
                for row in conn.execute(text(query)):
                    print("  " + " | ".join(str(value) for value in row))

        banner("crm_opportunity columns")
        print("  name                             | type                        | null | default")
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT column_name, data_type, is_nullable, column_default,
                           character_maximum_length, numeric_precision, numeric_scale
                    FROM information_schema.columns
                    WHERE table_schema = current_schema() AND table_name = 'crm_opportunity'
                    ORDER BY ordinal_position
                    """
                )
            ).mappings()
            for row in rows:
                type_text = row["data_type"]
                if row["character_maximum_length"]:
                    type_text += f"({row['character_maximum_length']})"
                elif row["numeric_precision"] and row["numeric_scale"] is not None:
                    type_text += f"({row['numeric_precision']},{row['numeric_scale']})"
                default = row["column_default"] or ""
                print(f"  {row['column_name']:<32} | {type_text:<27} | {row['is_nullable']:<4} | {default}")

        banner("constraints on crm_opportunity")
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT c.conname, c.contype, pg_get_constraintdef(c.oid) AS definition
                    FROM pg_constraint c
                    JOIN pg_class t ON t.oid = c.conrelid
                    JOIN pg_namespace n ON n.oid = t.relnamespace
                    WHERE n.nspname = current_schema() AND t.relname = 'crm_opportunity'
                    ORDER BY c.contype, c.conname
                    """
                )
            ).mappings()
            for row in rows:
                print(f"  [{row['contype']}] {row['conname']}")
                print(f"        {row['definition']}")

        banner("indexes on crm_opportunity")
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT i.relname, pg_get_indexdef(i.oid) AS definition
                    FROM pg_index x
                    JOIN pg_class i ON i.oid = x.indexrelid
                    JOIN pg_class t ON t.oid = x.indrelid
                    JOIN pg_namespace n ON n.oid = t.relnamespace
                    WHERE n.nspname = current_schema() AND t.relname = 'crm_opportunity'
                    ORDER BY i.relname
                    """
                )
            ).mappings()
            for row in rows:
                print(f"  {row['definition']}")

        banner("foreign keys in the schema (all tables)")
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    """
                    SELECT c.conname, src.relname AS source_table, dst.relname AS target_table,
                           pg_get_constraintdef(c.oid) AS definition
                    FROM pg_constraint c
                    JOIN pg_class src ON src.oid = c.conrelid
                    JOIN pg_class dst ON dst.oid = c.confrelid
                    JOIN pg_namespace n ON n.oid = src.relnamespace
                    WHERE c.contype = 'f' AND n.nspname = current_schema()
                    ORDER BY src.relname, c.conname
                    """
                )
            ).mappings()
            for row in rows:
                print(
                    f"  {row['conname']}  ({row['source_table']} -> {row['target_table']})"
                )
                print(f"        {row['definition']}")
    finally:
        engine.dispose()
        cleanup = make_engine(url)
        with cleanup.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE'))
        cleanup.dispose()
        print(f"\nschema {SCHEMA} dropped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

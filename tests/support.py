"""Helpers shared by the test modules: seeding rows and reading catalog metadata."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

INSERT_OPPORTUNITY = text(
    """
    INSERT INTO crm_opportunity (
        org_id, company_id, name, owner_user_id, stage, lost_reason,
        expected_first_year_amount_fen, win_probability, seats_needed, area_sqm,
        expected_close_date
    ) VALUES (
        :org_id, :company_id, :name, :owner_user_id, :stage, :lost_reason,
        :amount, :win_probability, :seats_needed, :area_sqm, :expected_close_date
    )
    RETURNING id
    """
)

INSERT_OPPORTUNITY_BULK = text(
    """
    INSERT INTO crm_opportunity (
        org_id, company_id, name, owner_user_id, stage, lost_reason,
        expected_first_year_amount_fen, win_probability, seats_needed, area_sqm,
        expected_close_date
    ) VALUES (
        :org_id, :company_id, :name, :owner_user_id, :stage, :lost_reason,
        :amount, :win_probability, :seats_needed, :area_sqm, :expected_close_date
    )
    """
)


def seed_company(engine: Engine, org_id: uuid.UUID | None = None) -> tuple[uuid.UUID, uuid.UUID]:
    """Insert one fictional member company; return (org_id, company_id)."""
    org = org_id or uuid.uuid4()
    with engine.begin() as conn:
        company_id = conn.execute(
            text(
                """
                INSERT INTO crm_company (org_id, name)
                VALUES (:org_id, :name)
                RETURNING id
                """
            ),
            {"org_id": org, "name": "Fictional Member Company"},
        ).scalar_one()
    return org, company_id


def insert_opportunity(engine: Engine, **overrides: Any) -> uuid.UUID:
    """Insert a valid opportunity through SQL, overriding only the fields asked for."""
    org_id, company_id = seed_company(engine)
    row: dict[str, Any] = {
        "org_id": org_id,
        "company_id": company_id,
        "name": "Fictional recruitment opportunity",
        "owner_user_id": uuid.uuid4(),
        "stage": "discovery",
        "lost_reason": None,
        "amount": 12_000_000,
        "win_probability": 40,
        "seats_needed": 12,
        "area_sqm": 180.5,
        "expected_close_date": date(2026, 3, 31),
    }
    row.update(overrides)
    with engine.begin() as conn:
        return conn.execute(INSERT_OPPORTUNITY, row).scalar_one()


def foreign_keys(engine: Engine) -> dict[str, dict]:
    """Foreign keys in the current schema, keyed by constraint name."""
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT c.conname,
                       src.relname AS source_table,
                       dst.relname AS target_table,
                       pg_get_constraintdef(c.oid) AS definition
                FROM pg_constraint c
                JOIN pg_class src ON src.oid = c.conrelid
                JOIN pg_class dst ON dst.oid = c.confrelid
                JOIN pg_namespace n ON n.oid = src.relnamespace
                WHERE c.contype = 'f' AND n.nspname = current_schema()
                """
            )
        ).mappings()
        return {row["conname"]: dict(row) for row in rows}


def index_columns(engine: Engine, table: str) -> dict[str, str]:
    """Index name -> comma separated column list in index order."""
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT i.relname AS index_name,
                       string_agg(a.attname, ',' ORDER BY k.ord) AS columns
                FROM pg_index x
                JOIN pg_class i ON i.oid = x.indexrelid
                JOIN pg_class t ON t.oid = x.indrelid
                JOIN pg_namespace n ON n.oid = t.relnamespace
                JOIN LATERAL unnest(x.indkey::int2[]) WITH ORDINALITY AS k(attnum, ord)
                     ON true
                JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = k.attnum
                WHERE n.nspname = current_schema()
                  AND t.relname = :table
                  AND x.indisprimary = false
                GROUP BY i.relname
                """
            ),
            {"table": table},
        ).mappings()
        return {row["index_name"]: row["columns"] for row in rows}


def check_constraint_names(engine: Engine, table: str) -> set[str]:
    """CHECK constraint names of one table."""
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT c.conname
                FROM pg_constraint c
                JOIN pg_class t ON t.oid = c.conrelid
                JOIN pg_namespace n ON n.oid = t.relnamespace
                WHERE c.contype = 'c' AND n.nspname = current_schema()
                  AND t.relname = :table
                """
            ),
            {"table": table},
        ).scalars()
        return set(rows)


def seed_pipeline(engine: Engine, rows: int = 4000) -> uuid.UUID:
    """Insert ``rows`` fictional opportunities spread over stages and close dates."""
    org_id, company_id = seed_company(engine)
    stages = ["discovery", "site_visit", "proposal", "negotiation", "won", "lost"]
    start = date(2026, 1, 5)
    payload = []
    for i in range(rows):
        payload.append(
            {
                "org_id": org_id,
                "company_id": company_id,
                "name": f"Fictional opportunity {i:05d}",
                "owner_user_id": uuid.uuid4(),
                "stage": stages[i % len(stages)],
                "lost_reason": "price" if stages[i % len(stages)] == "lost" else None,
                "amount": 500_000 + i * 1000,
                "win_probability": i % 101,
                "seats_needed": i % 40,
                "area_sqm": (i % 500) + 0.5,
                "expected_close_date": start + timedelta(days=i % 120),
            }
        )
    with engine.begin() as conn:
        conn.execute(INSERT_OPPORTUNITY_BULK, payload)
        conn.execute(text("ANALYZE crm_opportunity"))
    return org_id


def explain(engine: Engine, statement: str, force_index: bool = False) -> list[str]:
    """Return the EXPLAIN (ANALYZE, BUFFERS) plan lines of a statement."""
    with engine.begin() as conn:
        if force_index:
            conn.execute(text("SET LOCAL enable_seqscan = off"))
        rows = conn.execute(
            text("EXPLAIN (ANALYZE, BUFFERS) " + statement)
        ).scalars()
        return list(rows)

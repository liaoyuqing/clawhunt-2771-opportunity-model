"""Seed a throw-away schema with fictional rows and print the pipeline EXPLAIN plans.

Usage (the DSN is read from the environment, never from a file):

    PG16_URL=<dsn> python scripts/explain_demo.py

The script creates PG16_SCHEMA (default ch2771_explain), migrates it to head,
inserts fictional multi-tenant rows, runs ANALYZE, prints EXPLAIN (ANALYZE,
BUFFERS) for the three pipeline queries and drops the schema again.
"""

from __future__ import annotations

import os
import sys
import uuid
from datetime import date, timedelta
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from crm.db import MASKED_DSN, database_url, make_engine  # noqa: E402

SCHEMA = os.environ.get("PG16_SCHEMA", "ch2771_explain").strip() or "ch2771_explain"
ORG_COUNT = int(os.environ.get("EXPLAIN_ORGS", "40"))
ROW_COUNT = int(os.environ.get("EXPLAIN_ROWS", "20000"))

BULK_INSERT = text(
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

STAGES = ["discovery", "site_visit", "proposal", "negotiation", "won", "lost"]


def banner(title: str) -> None:
    """Print a section header into the evidence log."""
    print()
    print("=" * 78)
    print(title)
    print("=" * 78)


def migrate(engine, url: str) -> None:
    """Bring the throw-away schema to head."""
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(REPO_ROOT / "crm" / "migrations"))
    # configparser interpolation: a DSN may contain '%'.
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    cfg.attributes["schema"] = SCHEMA
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")


def seed(engine) -> int:
    """Insert fictional tenants, companies, owners and pipeline rows."""
    orgs = [uuid.uuid4() for _ in range(ORG_COUNT)]
    owners = [uuid.uuid4() for _ in range(25)]
    start = date(2026, 1, 5)
    with engine.begin() as conn:
        companies: dict[uuid.UUID, uuid.UUID] = {}
        for index, org in enumerate(orgs):
            companies[org] = conn.execute(
                text(
                    """
                    INSERT INTO crm_company (org_id, name)
                    VALUES (:org_id, :name) RETURNING id
                    """
                ),
                {"org_id": org, "name": f"Fictional Member Company {index:03d}"},
            ).scalar_one()
        rows = []
        for i in range(ROW_COUNT):
            org = orgs[i % ORG_COUNT]
            stage = STAGES[i % len(STAGES)]
            rows.append(
                {
                    "org_id": org,
                    "company_id": companies[org],
                    "name": f"Fictional opportunity {i:06d}",
                    "owner_user_id": owners[i % len(owners)],
                    "stage": stage,
                    "lost_reason": "price" if stage == "lost" else None,
                    "amount": 500_000 + (i % 900) * 1_000,
                    "win_probability": i % 101,
                    "seats_needed": i % 40,
                    "area_sqm": (i % 500) + 0.5,
                    "expected_close_date": start + timedelta(days=i % 180),
                }
            )
        conn.execute(BULK_INSERT, rows)
        conn.execute(text("ANALYZE crm_opportunity"))
        return conn.execute(text("SELECT count(*) FROM crm_opportunity")).scalar_one()


def show_plan(conn, label: str, statement: str, force_index: bool = False) -> None:
    """Print one EXPLAIN (ANALYZE, BUFFERS) plan."""
    print(f"-- {label}")
    print(f"--   {statement}")
    if force_index:
        conn.execute(text("SET LOCAL enable_seqscan = off"))
    plan = conn.execute(text("EXPLAIN (ANALYZE, BUFFERS) " + statement)).scalars()
    for line in plan:
        print("   " + line)
    print()


def main() -> int:
    """Run the demo and return a shell exit code."""
    url = database_url()
    print(f"DSN      : {MASKED_DSN}")
    print(f"schema   : {SCHEMA}")
    print(f"orgs     : {ORG_COUNT}")
    print(f"rows     : {ROW_COUNT}")

    admin = make_engine(url)
    with admin.begin() as conn:
        conn.execute(text(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE'))
        conn.execute(text(f'CREATE SCHEMA "{SCHEMA}"'))
        version = conn.execute(text("SELECT version()")).scalar_one()
        vector = conn.execute(
            text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        ).scalar()
    admin.dispose()

    banner("environment")
    print("server   : " + version)
    print("pgvector : " + (vector or "not installed"))

    engine = make_engine(url, SCHEMA)
    try:
        migrate(engine, url)
        total = seed(engine)
        banner("seeded data")
        print(f"opportunities : {total}")

        banner("indexes")
        with engine.connect() as conn:
            for row in conn.execute(
                text(
                    """
                    SELECT i.relname, pg_get_indexdef(i.oid) AS definition
                    FROM pg_index x
                    JOIN pg_class i ON i.oid = x.indexrelid
                    JOIN pg_class t ON t.oid = x.indrelid
                    JOIN pg_namespace n ON n.oid = t.relnamespace
                    WHERE n.nspname = current_schema()
                      AND t.relname = 'crm_opportunity'
                      AND x.indisprimary = false
                    ORDER BY i.relname
                    """
                )
            ):
                print(f"{row.relname}\n    {row.definition}")

        banner("query targets: one real row per index")
        with engine.connect() as conn:
            q1_row = conn.execute(
                text(
                    "SELECT org_id, stage, min(expected_close_date) AS lo, "
                    "max(expected_close_date) AS hi FROM crm_opportunity "
                    "WHERE stage = 'proposal' GROUP BY org_id, stage "
                    "ORDER BY count(*) DESC LIMIT 1"
                )
            ).one()
            q2_row = conn.execute(
                text(
                    "SELECT org_id, owner_user_id, stage FROM crm_opportunity "
                    "WHERE stage = 'negotiation' ORDER BY org_id, owner_user_id LIMIT 1"
                )
            ).one()
            q3_row = conn.execute(
                text(
                    "SELECT org_id, company_id FROM crm_opportunity "
                    "ORDER BY org_id, company_id LIMIT 1"
                )
            ).one()
            q4_row = conn.execute(
                text(
                    "SELECT name, lost_reason FROM crm_opportunity "
                    "WHERE lost_reason IS NOT NULL ORDER BY name LIMIT 1"
                )
            ).one()
        print(f"Q1 org={q1_row.org_id} stage={q1_row.stage} close {q1_row.lo}..{q1_row.hi}")
        print(f"Q2 org={q2_row.org_id} owner={q2_row.owner_user_id} stage={q2_row.stage}")
        print(f"Q3 org={q3_row.org_id} company={q3_row.company_id}")
        print(f"Q4 name={q4_row.name} lost_reason={q4_row.lost_reason}")

        banner("Q1 stage + expected close date (planner default)")
        q1 = (
            "SELECT id, name FROM crm_opportunity "
            f"WHERE org_id = '{q1_row.org_id}' AND stage = '{q1_row.stage}' "
            f"AND expected_close_date BETWEEN DATE '{q1_row.lo}' AND DATE '{q1_row.hi}'"
        )
        with engine.begin() as conn:
            show_plan(conn, "Q1 as the planner chooses", q1)

        banner("Q1 stage + expected close date (enable_seqscan = off)")
        with engine.begin() as conn:
            show_plan(conn, "Q1 with sequential scans discouraged", q1, force_index=True)

        banner("Q2 owner + stage")
        q2 = (
            "SELECT id, name FROM crm_opportunity "
            f"WHERE org_id = '{q2_row.org_id}' AND owner_user_id = '{q2_row.owner_user_id}' "
            f"AND stage = '{q2_row.stage}'"
        )
        with engine.begin() as conn:
            show_plan(conn, "Q2 as the planner chooses", q2)

        banner("Q3 company")
        q3 = (
            "SELECT id, name FROM crm_opportunity "
            f"WHERE org_id = '{q3_row.org_id}' AND company_id = '{q3_row.company_id}'"
        )
        with engine.begin() as conn:
            show_plan(conn, "Q3 as the planner chooses", q3)

        banner("Q4 reverse control: no pipeline index can serve this filter")
        q4 = (
            "SELECT id FROM crm_opportunity "
            f"WHERE name = '{q4_row.name}' AND lost_reason = '{q4_row.lost_reason}'"
        )
        with engine.begin() as conn:
            show_plan(conn, "Q4 with sequential scans discouraged", q4, force_index=True)
    finally:
        engine.dispose()
        cleanup = make_engine(url)
        with cleanup.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{SCHEMA}" CASCADE'))
        cleanup.dispose()
        print(f"schema {SCHEMA} dropped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

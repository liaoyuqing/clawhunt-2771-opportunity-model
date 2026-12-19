"""Offline contract tests: runnable without PG16_URL, without a database connection.

These tests pin the ORM metadata, the migration SQL emitted by Alembic in offline
(``as_sql``) mode, and the schema-pinning helper.  They complement the live
PostgreSQL 16 suite: no engine is created here and no socket is opened, so they
pass in a sandbox that has no database at all (the live suite skips instead).
"""

from __future__ import annotations

import ast
import importlib.util
import inspect
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import AddConstraint, CreateTable

import crm.db as crm_db
from crm.db import make_engine, pin_search_path
from crm.models import Interaction, Lead, Opportunity

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSIONS = REPO_ROOT / "crm" / "migrations" / "versions"

FK_INTERACTION = "fk_crm_interaction_opportunity_id_crm_opportunity"
FK_LEAD = "fk_crm_lead_converted_opportunity_id_crm_opportunity"

EXPECTED_CHECK_NAMES = {
    "ck_crm_opportunity_stage_enum",
    "ck_crm_opportunity_membership_tier_enum",
    "ck_crm_opportunity_space_type_enum",
    "ck_crm_opportunity_lost_reason_enum",
    "ck_crm_opportunity_stage_lost_requires_reason",
    "ck_crm_opportunity_win_probability_range",
    "ck_crm_opportunity_amount_non_negative",
    "ck_crm_opportunity_seats_non_negative",
    "ck_crm_opportunity_area_non_negative",
}


def _compile(element: Any) -> str:
    return str(element.compile(dialect=postgresql.dialect()))


def _load_migration(filename: str, module_name: str):
    """Load a migration file by path; migrations import the ``op`` proxy at import time."""
    path = VERSIONS / filename
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_offline_migration(module: Any, method: str, operations: Operations) -> None:
    """Call upgrade()/downgrade() with the module-level ``op`` redirected to our Operations."""
    original = module.op
    module.op = operations
    try:
        getattr(module, method)()
    finally:
        module.op = original


def _offline_operations(buffer: StringIO) -> Operations:
    context = MigrationContext.configure(
        dialect_name="postgresql",
        opts={"as_sql": True, "output_buffer": buffer, "literal_binds": True},
    )
    return Operations(context)


class _ScalarResult:
    def __init__(self, value: Any) -> None:
        self._value = value

    def scalar_one(self) -> Any:
        return self._value


class _RecordingConnection:
    """Minimal DBAPI-free stand-in for the two connection calls pin_search_path makes."""

    def __init__(self, actual: Any) -> None:
        self.calls: list[str] = []
        self._actual = actual
        self.dialect = SimpleNamespace(
            identifier_preparer=SimpleNamespace(
                quote=lambda identifier: '"' + identifier.replace('"', '""') + '"'
            )
        )

    def exec_driver_sql(self, statement: str) -> _ScalarResult:
        self.calls.append(statement)
        if statement == "SELECT current_schema()":
            return _ScalarResult(self._actual)
        return _ScalarResult(None)


# ---------------------------------------------------------------------------
# a) ORM metadata contract
# ---------------------------------------------------------------------------


def test_metadata_amount_column_is_bigint() -> None:
    column = Opportunity.__table__.c.expected_first_year_amount_fen
    assert column.nullable is True
    assert isinstance(column.type, sa.BigInteger)
    ddl = _compile(CreateTable(Opportunity.__table__))
    assert "expected_first_year_amount_fen BIGINT" in ddl


def test_metadata_has_all_nine_named_check_constraints() -> None:
    checks = {
        constraint.name: constraint
        for constraint in Opportunity.__table__.constraints
        if isinstance(constraint, sa.CheckConstraint)
    }
    assert set(checks) == EXPECTED_CHECK_NAMES
    assert len(checks) == 9
    texts = {name: str(constraint.sqltext) for name, constraint in checks.items()}
    assert texts["ck_crm_opportunity_stage_lost_requires_reason"] == (
        "stage <> 'lost' OR lost_reason IS NOT NULL"
    )
    assert texts["ck_crm_opportunity_amount_non_negative"] == (
        "expected_first_year_amount_fen IS NULL OR expected_first_year_amount_fen >= 0"
    )
    assert "expected_first_year_amount_fen >= 0" in texts["ck_crm_opportunity_amount_non_negative"]
    assert "win_probability >= 0" in texts["ck_crm_opportunity_win_probability_range"]
    assert "win_probability <= 100" in texts["ck_crm_opportunity_win_probability_range"]
    assert "seats_needed >= 0" in texts["ck_crm_opportunity_seats_non_negative"]
    assert "area_sqm >= 0" in texts["ck_crm_opportunity_area_non_negative"]
    assert "stage IN (" in texts["ck_crm_opportunity_stage_enum"]
    assert "lost_reason IN (" in texts["ck_crm_opportunity_lost_reason_enum"]


def test_metadata_checks_compiled_in_postgresql_ddl() -> None:
    ddl = _compile(CreateTable(Opportunity.__table__))
    assert "expected_first_year_amount_fen BIGINT" in ddl
    assert (
        "CONSTRAINT ck_crm_opportunity_stage_lost_requires_reason "
        "CHECK (stage <> 'lost' OR lost_reason IS NOT NULL)"
    ) in ddl
    assert (
        "CONSTRAINT ck_crm_opportunity_amount_non_negative CHECK "
        "(expected_first_year_amount_fen IS NULL OR expected_first_year_amount_fen >= 0)"
    ) in ddl
    for name in EXPECTED_CHECK_NAMES:
        assert f"CONSTRAINT {name} CHECK" in ddl


def test_metadata_interaction_foreign_key_and_ddl() -> None:
    column = Interaction.__table__.c.opportunity_id
    foreign_keys = list(column.foreign_keys)
    assert len(foreign_keys) == 1
    fk = foreign_keys[0]
    assert fk.target_fullname == "crm_opportunity.id"
    assert fk.ondelete == "SET NULL"
    assert fk.constraint.name == FK_INTERACTION
    constraint = next(
        item for item in Interaction.__table__.foreign_key_constraints if item.name == FK_INTERACTION
    )
    assert [col.name for col in constraint.columns] == ["opportunity_id"]
    assert [element.target_fullname for element in constraint.elements] == ["crm_opportunity.id"]
    assert constraint.ondelete == "SET NULL"
    ddl = _compile(CreateTable(Interaction.__table__))
    assert (
        f"CONSTRAINT {FK_INTERACTION} FOREIGN KEY(opportunity_id) "
        "REFERENCES crm_opportunity (id) ON DELETE SET NULL"
    ) in ddl


def test_metadata_lead_foreign_key_and_ddl() -> None:
    column = Lead.__table__.c.converted_opportunity_id
    foreign_keys = list(column.foreign_keys)
    assert len(foreign_keys) == 1
    fk = foreign_keys[0]
    assert fk.target_fullname == "crm_opportunity.id"
    assert fk.ondelete == "SET NULL"
    assert fk.constraint.name == FK_LEAD
    constraint = next(
        item for item in Lead.__table__.foreign_key_constraints if item.name == FK_LEAD
    )
    assert [col.name for col in constraint.columns] == ["converted_opportunity_id"]
    assert [element.target_fullname for element in constraint.elements] == ["crm_opportunity.id"]
    assert constraint.ondelete == "SET NULL"
    # crm_lead marks this FK use_alter=True (cycle with crm_opportunity.lead_id),
    # so CreateTable() leaves it out; the compiled AddConstraint DDL is the
    # offline-visible ALTER TABLE ... ADD CONSTRAINT emitted by metadata.create_all().
    ddl = _compile(AddConstraint(constraint))
    assert (
        f"ALTER TABLE crm_lead ADD CONSTRAINT {FK_LEAD} "
        "FOREIGN KEY(converted_opportunity_id) REFERENCES crm_opportunity (id) ON DELETE SET NULL"
    ) in ddl


# ---------------------------------------------------------------------------
# b) Alembic migration logic executed offline (SQL emitted, no database)
# ---------------------------------------------------------------------------


def test_migration_offline_upgrade_sql_builds_the_contract() -> None:
    buffer = StringIO()
    operations = _offline_operations(buffer)
    migration_0001 = _load_migration("0001_baseline_crm_stubs.py", "crm_offline_0001")
    migration_0002 = _load_migration("0002_crm_opportunity.py", "crm_offline_0002")

    _run_offline_migration(migration_0001, "upgrade", operations)
    sql_0001 = buffer.getvalue()
    assert "CREATE TABLE crm_company" in sql_0001
    assert "CREATE TABLE crm_lead" in sql_0001
    assert "CREATE TABLE crm_interaction" in sql_0001

    _run_offline_migration(migration_0002, "upgrade", operations)
    sql = buffer.getvalue()
    upgrade_sql = sql[len(sql_0001):]
    assert "CREATE TABLE crm_opportunity" in upgrade_sql
    # 0002 defines the amount column inside CREATE TABLE, not as a separate
    # ADD COLUMN; the two ADD COLUMN statements add the back-reference pointers.
    assert "expected_first_year_amount_fen BIGINT" in upgrade_sql
    assert "ALTER TABLE crm_interaction ADD COLUMN opportunity_id" in upgrade_sql
    assert "ALTER TABLE crm_lead ADD COLUMN converted_opportunity_id" in upgrade_sql
    assert (
        "CONSTRAINT ck_crm_opportunity_stage_lost_requires_reason "
        "CHECK (stage <> 'lost' OR lost_reason IS NOT NULL)"
    ) in upgrade_sql
    assert (
        "CONSTRAINT ck_crm_opportunity_amount_non_negative CHECK "
        "(expected_first_year_amount_fen IS NULL OR expected_first_year_amount_fen >= 0)"
    ) in upgrade_sql
    for name in EXPECTED_CHECK_NAMES:
        assert f"CONSTRAINT {name} CHECK" in upgrade_sql
    assert (
        f"ALTER TABLE crm_interaction ADD CONSTRAINT {FK_INTERACTION} "
        "FOREIGN KEY(opportunity_id) REFERENCES crm_opportunity (id) ON DELETE SET NULL;"
    ) in upgrade_sql
    assert (
        f"ALTER TABLE crm_lead ADD CONSTRAINT {FK_LEAD} "
        "FOREIGN KEY(converted_opportunity_id) REFERENCES crm_opportunity (id) ON DELETE SET NULL;"
    ) in upgrade_sql
    for index in (
        "ix_crm_opportunity_org_stage_close",
        "ix_crm_opportunity_org_owner_stage",
        "ix_crm_opportunity_org_company",
    ):
        assert f"CREATE INDEX {index} ON crm_opportunity" in upgrade_sql


def test_migration_offline_downgrade_sql_removes_back_references_and_table() -> None:
    buffer = StringIO()
    operations = _offline_operations(buffer)
    migration_0002 = _load_migration("0002_crm_opportunity.py", "crm_offline_0002_down")
    _run_offline_migration(migration_0002, "downgrade", operations)
    sql = buffer.getvalue()

    assert f"ALTER TABLE crm_lead DROP CONSTRAINT {FK_LEAD};" in sql
    assert f"ALTER TABLE crm_interaction DROP CONSTRAINT {FK_INTERACTION};" in sql
    assert "ALTER TABLE crm_lead DROP COLUMN converted_opportunity_id;" in sql
    assert "ALTER TABLE crm_interaction DROP COLUMN opportunity_id;" in sql
    for index in (
        "ix_crm_opportunity_org_company",
        "ix_crm_opportunity_org_owner_stage",
        "ix_crm_opportunity_org_stage_close",
    ):
        assert f"DROP INDEX {index};" in sql
    # The 0002 downgrade removes the whole opportunity table.  The amount
    # column lives on that table, so it disappears with DROP TABLE rather than
    # via a standalone DROP COLUMN expected_first_year_amount_fen statement.
    assert "DROP TABLE crm_opportunity;" in sql
    assert "DROP COLUMN expected_first_year_amount_fen" not in sql
    table_drop = sql.index("DROP TABLE crm_opportunity;")
    assert sql.index(f"DROP CONSTRAINT {FK_LEAD};") < table_drop
    assert sql.index(f"DROP CONSTRAINT {FK_INTERACTION};") < table_drop


def test_migration_script_directory_has_single_head_and_chain() -> None:
    config = Config()
    config.set_main_option("script_location", str(REPO_ROOT / "crm" / "migrations"))
    scripts = ScriptDirectory.from_config(config)
    assert scripts.get_heads() == ["0002"]
    assert scripts.get_current_head() == "0002"
    revision_0002 = scripts.get_revision("0002")
    revision_0001 = scripts.get_revision("0001")
    assert revision_0002.down_revision == "0001"
    assert revision_0001.down_revision is None
    assert [(rev.revision, rev.down_revision) for rev in scripts.walk_revisions()] == [
        ("0002", "0001"),
        ("0001", None),
    ]


# ---------------------------------------------------------------------------
# c) pin_search_path / make_engine offline unit behaviour
# ---------------------------------------------------------------------------


def test_pin_search_path_pins_then_verifies_and_returns_schema() -> None:
    connection = _RecordingConnection(actual="ch2771_unit")
    actual = pin_search_path(connection, "ch2771_unit")
    assert actual == "ch2771_unit"
    assert connection.calls == [
        'SET LOCAL search_path TO "ch2771_unit"',
        "SELECT current_schema()",
    ]


def test_pin_search_path_rejects_mismatch_and_none() -> None:
    schema = "ch2771_unit"
    for actual in ("public", None):
        connection = _RecordingConnection(actual=actual)
        with pytest.raises(RuntimeError) as excinfo:
            pin_search_path(connection, schema)
        message = str(excinfo.value)
        assert "expected" in message
        assert "got" in message
        assert repr(schema) in message
        assert repr(actual) in message
        assert "refusing to continue against an unexpected schema" in message
        assert connection.calls == [
            'SET LOCAL search_path TO "ch2771_unit"',
            "SELECT current_schema()",
        ]


def test_make_engine_does_not_use_connect_args_or_options(monkeypatch: pytest.MonkeyPatch) -> None:
    source = inspect.getsource(crm_db)
    assert "connect_args" not in source
    tree = ast.parse(source)
    forbidden_keywords: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for keyword in node.keywords:
                if keyword.arg in {"connect_args", "options"}:
                    forbidden_keywords.append(keyword.arg)
    assert forbidden_keywords == []

    class _DummyEngine:
        pass

    dummy_engine = _DummyEngine()
    captured: dict[str, Any] = {}

    def fake_create_engine(url: str, **kwargs: Any) -> _DummyEngine:
        captured["url"] = url
        captured["kwargs"] = kwargs
        return dummy_engine

    listened: list[tuple[Any, str, Any]] = []
    monkeypatch.setattr(crm_db, "create_engine", fake_create_engine)
    monkeypatch.setattr(
        crm_db.event,
        "listen",
        lambda target, name, listener: listened.append((target, name, listener)),
    )

    dsn = "postgresql+psycopg://***@***:5433/***"
    engine = make_engine(dsn, "ch2771_unit")
    assert engine is dummy_engine
    assert captured["url"] == dsn
    assert captured["kwargs"] == {"pool_pre_ping": True, "future": True}
    assert "connect_args" not in captured["kwargs"]
    assert "options" not in captured["kwargs"]
    assert len(listened) == 1
    target, event_name, listener = listened[0]
    assert target is dummy_engine
    assert event_name == "begin"
    assert callable(listener)

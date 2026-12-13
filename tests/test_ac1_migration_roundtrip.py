"""AC1: upgrade / downgrade round trip succeeds and ``alembic check`` is clean."""

from __future__ import annotations

from .conftest import MigrationHarness


OPPORTUNITY_COLUMNS = {
    "id",
    "org_id",
    "site_id",
    "created_at",
    "created_by",
    "updated_at",
    "deleted_at",
    "company_id",
    "lead_id",
    "name",
    "owner_user_id",
    "stage",
    "stage_changed_at",
    "expected_first_year_amount_fen",
    "membership_tier",
    "space_type",
    "seats_needed",
    "area_sqm",
    "expected_move_in_date",
    "expected_close_date",
    "win_probability",
    "lost_reason",
    "closed_at",
    "merged_into_id",
}


def test_upgrade_head_creates_opportunity_table(migrated: MigrationHarness) -> None:
    """After upgrade head the table and its alembic revision exist."""
    assert "crm_opportunity" in migrated.tables()
    assert migrated.revision() == "0002"
    assert set(migrated.columns("crm_opportunity")) == OPPORTUNITY_COLUMNS


def test_upgrade_head_uses_expected_column_types(migrated: MigrationHarness) -> None:
    """Declared types survive the migration: fen is bigint, enums are varchar(20)."""
    columns = migrated.columns("crm_opportunity")
    assert columns["expected_first_year_amount_fen"]["data_type"] == "bigint"
    assert columns["stage"]["data_type"] == "character varying"
    assert columns["stage"]["character_maximum_length"] == 20
    assert columns["membership_tier"]["character_maximum_length"] == 20
    assert columns["space_type"]["character_maximum_length"] == 20
    assert columns["lost_reason"]["character_maximum_length"] == 20
    assert columns["name"]["character_maximum_length"] == 100
    assert columns["area_sqm"]["data_type"] == "numeric"
    assert columns["area_sqm"]["numeric_precision"] == 8
    assert columns["area_sqm"]["numeric_scale"] == 2
    assert columns["win_probability"]["data_type"] == "smallint"
    assert columns["seats_needed"]["data_type"] == "integer"
    assert columns["expected_close_date"]["data_type"] == "date"
    assert columns["expected_move_in_date"]["data_type"] == "date"
    assert columns["stage_changed_at"]["data_type"] == "timestamp with time zone"
    assert columns["closed_at"]["data_type"] == "timestamp with time zone"


def test_downgrade_base_removes_the_opportunity_table(harness: MigrationHarness) -> None:
    """downgrade base returns the schema to the empty state."""
    harness.upgrade("head")
    assert "crm_opportunity" in harness.tables()
    harness.downgrade("base")
    assert "crm_opportunity" not in harness.tables()
    assert harness.revision() is None


def test_upgrade_downgrade_upgrade_round_trip(harness: MigrationHarness) -> None:
    """Two full cycles run without error and leave the table behind."""
    for _ in range(2):
        harness.upgrade("head")
        assert "crm_opportunity" in harness.tables()
        harness.downgrade("base")
        assert "crm_opportunity" not in harness.tables()
    harness.upgrade("head")
    assert "crm_opportunity" in harness.tables()
    assert harness.revision() == "0002"


def test_alembic_check_reports_no_drift(migrated: MigrationHarness) -> None:
    """``alembic check`` raises when autogenerate would emit anything; it must not."""
    migrated.check()


def test_stub_tables_exist_for_the_foreign_keys(migrated: MigrationHarness) -> None:
    """The three CRM tables the opportunity row points at are present."""
    tables = migrated.tables()
    assert {"crm_company", "crm_lead", "crm_interaction"} <= tables
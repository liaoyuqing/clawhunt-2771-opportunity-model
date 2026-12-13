"""Pipeline indexes: they exist with the declared column order and the planner uses them."""

from __future__ import annotations

from sqlalchemy import text

from crm.models.opportunity import (
    INDEX_ORG_COMPANY,
    INDEX_ORG_OWNER_STAGE,
    INDEX_ORG_STAGE_CLOSE,
)
from .support import explain, index_columns, seed_pipeline


def test_three_pipeline_indexes_exist_with_declared_columns(migrated) -> None:
    """Index names and column order match the specification."""
    indexes = index_columns(migrated.engine, "crm_opportunity")
    assert indexes[INDEX_ORG_STAGE_CLOSE] == "org_id,stage,expected_close_date"
    assert indexes[INDEX_ORG_OWNER_STAGE] == "org_id,owner_user_id,stage"
    assert indexes[INDEX_ORG_COMPANY] == "org_id,company_id"


def test_stage_close_query_uses_the_stage_close_index(migrated) -> None:
    """A stage + close-date filter is served by ix_crm_opportunity_org_stage_close."""
    org_id = seed_pipeline(migrated.engine)
    statement = (
        "SELECT id FROM crm_opportunity "
        f"WHERE org_id = '{org_id}' AND stage = 'proposal' "
        "AND expected_close_date BETWEEN DATE '2026-02-01' AND DATE '2026-02-28'"
    )
    plan = "\n".join(explain(migrated.engine, statement, force_index=True))
    assert INDEX_ORG_STAGE_CLOSE in plan
    assert "Index Scan" in plan


def test_owner_stage_query_uses_the_owner_stage_index(migrated) -> None:
    """A per-owner stage lookup is served by ix_crm_opportunity_org_owner_stage."""
    org_id = seed_pipeline(migrated.engine)
    owner = "SELECT owner_user_id FROM crm_opportunity LIMIT 1"
    statement = (
        "SELECT id FROM crm_opportunity "
        f"WHERE org_id = '{org_id}' AND owner_user_id = ({owner}) "
        "AND stage = 'negotiation'"
    )
    plan = "\n".join(explain(migrated.engine, statement, force_index=True))
    assert INDEX_ORG_OWNER_STAGE in plan


def test_company_query_uses_the_company_index(migrated) -> None:
    """A company lookup is served by ix_crm_opportunity_org_company."""
    org_id = seed_pipeline(migrated.engine)
    company = "SELECT company_id FROM crm_company LIMIT 1"
    statement = (
        "SELECT id FROM crm_opportunity "
        f"WHERE org_id = '{org_id}' AND company_id = ({company})"
    )
    plan = "\n".join(explain(migrated.engine, statement, force_index=True))
    assert INDEX_ORG_COMPANY in plan


def test_unindexed_column_does_not_use_a_pipeline_index(migrated) -> None:
    """Reverse control: a filter with no matching index falls back to a scan."""
    seed_pipeline(migrated.engine)
    statement = (
        "SELECT id FROM crm_opportunity "
        "WHERE name = 'Fictional opportunity 00042' AND lost_reason = 'price'"
    )
    plan = "\n".join(explain(migrated.engine, statement, force_index=True))
    assert "Seq Scan" in plan
    assert INDEX_ORG_STAGE_CLOSE not in plan
    assert INDEX_ORG_OWNER_STAGE not in plan
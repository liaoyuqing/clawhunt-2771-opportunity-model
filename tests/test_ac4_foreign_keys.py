"""AC4: both back-reference foreign keys exist after upgrade and vanish on downgrade."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from .conftest import MigrationHarness
from .support import foreign_keys, insert_opportunity, seed_company

FK_INTERACTION = "fk_crm_interaction_opportunity_id_crm_opportunity"
FK_LEAD_CONVERTED = "fk_crm_lead_converted_opportunity_id_crm_opportunity"


def test_both_foreign_keys_exist_after_upgrade(migrated: MigrationHarness) -> None:
    """The two constraints are present and point at crm_opportunity."""
    keys = foreign_keys(migrated.engine)
    for name in (FK_INTERACTION, FK_LEAD_CONVERTED):
        assert name in keys, sorted(keys)
        assert keys[name]["target_table"] == "crm_opportunity"
    assert keys[FK_INTERACTION]["source_table"] == "crm_interaction"
    assert keys[FK_LEAD_CONVERTED]["source_table"] == "crm_lead"
    assert "ON DELETE SET NULL" in keys[FK_INTERACTION]["definition"]


def test_foreign_keys_are_enforced_after_upgrade(migrated: MigrationHarness) -> None:
    """A dangling pointer is refused by the database."""
    engine = migrated.engine
    with pytest.raises(IntegrityError) as caught:
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO crm_interaction (org_id, opportunity_id) VALUES (:org, :opp)"),
                {"org": uuid.uuid4(), "opp": uuid.uuid4()},
            )
    assert FK_INTERACTION in str(caught.value)


def test_valid_pointers_are_accepted(migrated: MigrationHarness) -> None:
    """Both columns accept a real opportunity id."""
    engine = migrated.engine
    org_id, _ = seed_company(engine)
    opportunity_id = insert_opportunity(engine, org_id=org_id)
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO crm_interaction (org_id, opportunity_id) VALUES (:org, :opp)"),
            {"org": org_id, "opp": opportunity_id},
        )
        conn.execute(
            text("INSERT INTO crm_lead (org_id, converted_opportunity_id) VALUES (:org, :opp)"),
            {"org": org_id, "opp": opportunity_id},
        )
    with engine.connect() as conn:
        assert conn.execute(
            text("SELECT count(*) FROM crm_lead WHERE converted_opportunity_id = :opp"),
            {"opp": opportunity_id},
        ).scalar_one() == 1


def test_both_foreign_keys_are_removed_after_downgrade(harness: MigrationHarness) -> None:
    """downgrade base drops the constraints and the columns that carried them."""
    harness.upgrade("head")
    assert set(foreign_keys(harness.engine)) >= {FK_INTERACTION, FK_LEAD_CONVERTED}
    harness.downgrade("base")
    remaining = foreign_keys(harness.engine)
    assert FK_INTERACTION not in remaining
    assert FK_LEAD_CONVERTED not in remaining
    assert "opportunity_id" not in harness.columns("crm_interaction")
    assert "converted_opportunity_id" not in harness.columns("crm_lead")
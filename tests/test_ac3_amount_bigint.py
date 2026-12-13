"""AC3: expected_first_year_amount_fen is bigint and rejects negative amounts."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from crm.models.opportunity import CONSTRAINT_AMOUNT_NON_NEGATIVE
from .support import insert_opportunity


def test_amount_column_is_bigint(migrated) -> None:
    """information_schema reports bigint, and pg_catalog agrees."""
    assert migrated.columns("crm_opportunity")["expected_first_year_amount_fen"]["data_type"] == "bigint"
    with migrated.engine.connect() as conn:
        udt = conn.execute(
            text(
                """
                SELECT a.atttypid::regtype::text
                FROM pg_attribute a
                JOIN pg_class t ON t.oid = a.attrelid
                JOIN pg_namespace n ON n.oid = t.relnamespace
                WHERE n.nspname = current_schema()
                  AND t.relname = 'crm_opportunity'
                  AND a.attname = 'expected_first_year_amount_fen'
                """
            )
        ).scalar_one()
    assert udt == "bigint"


def test_negative_amount_is_rejected(migrated) -> None:
    """A negative fen amount violates the CHECK constraint."""
    with pytest.raises(IntegrityError) as caught:
        insert_opportunity(migrated.engine, amount=-1)
    message = str(caught.value)
    assert CONSTRAINT_AMOUNT_NON_NEGATIVE in message


def test_zero_amount_is_accepted(migrated) -> None:
    """Zero is the lower bound and is allowed."""
    assert insert_opportunity(migrated.engine, amount=0) is not None


def test_amount_above_int32_is_accepted(migrated) -> None:
    """2^31 fen exceeds a 32-bit integer, so bigint is genuinely needed."""
    big_amount = 2_147_483_648
    assert insert_opportunity(migrated.engine, amount=big_amount) is not None


def test_negative_seats_and_area_are_rejected(migrated) -> None:
    """The other non-negative dimensions are guarded too."""
    engine = migrated.engine
    with pytest.raises(IntegrityError) as seats:
        insert_opportunity(engine, seats_needed=-3)
    assert "ck_crm_opportunity_seats_non_negative" in str(seats.value)
    with pytest.raises(IntegrityError) as area:
        insert_opportunity(engine, area_sqm=-0.01)
    assert "ck_crm_opportunity_area_non_negative" in str(area.value)
"""AC2: stage = lost with an empty lost_reason is rejected by the CHECK constraint."""

from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError

from crm.models.opportunity import CONSTRAINT_LOST_REASON_REQUIRED, CONSTRAINT_STAGE_ENUM
from sqlalchemy.engine import Engine
from .support import insert_opportunity


def test_lost_without_reason_is_rejected(migrated) -> None:
    """The database refuses a lost opportunity that has no reason."""
    engine: Engine = migrated.engine
    with pytest.raises(IntegrityError) as caught:
        insert_opportunity(engine, stage="lost", lost_reason=None)
    message = str(caught.value)
    assert CONSTRAINT_LOST_REASON_REQUIRED in message
    assert "violates check constraint" in message


def test_lost_with_reason_is_accepted(migrated) -> None:
    """A lost opportunity that carries a reason is stored."""
    opportunity_id = insert_opportunity(migrated.engine, stage="lost", lost_reason="price")
    assert opportunity_id is not None


def test_open_stage_without_reason_is_accepted(migrated) -> None:
    """The CHECK is conditional: other stages need no reason."""
    for stage in ("discovery", "site_visit", "proposal", "negotiation", "won"):
        assert insert_opportunity(migrated.engine, stage=stage) is not None


def test_unknown_stage_is_rejected(migrated) -> None:
    """The stage column only accepts the six declared values."""
    with pytest.raises(IntegrityError) as caught:
        insert_opportunity(migrated.engine, stage="paused")
    assert CONSTRAINT_STAGE_ENUM in str(caught.value)


def test_unknown_lost_reason_is_rejected(migrated) -> None:
    """The lost_reason column only accepts the six declared values."""
    with pytest.raises(IntegrityError) as caught:
        insert_opportunity(migrated.engine, stage="lost", lost_reason="budget")
    assert "ck_crm_opportunity_lost_reason_enum" in str(caught.value)


def test_win_probability_outside_range_is_rejected(migrated) -> None:
    """win_probability is bounded to 0..100 by a CHECK constraint."""
    engine: Engine = migrated.engine
    for value in (-1, 101):
        with pytest.raises(IntegrityError) as caught:
            insert_opportunity(engine, win_probability=value)
        assert "ck_crm_opportunity_win_probability_range" in str(caught.value)
    for value in (0, 100):
        assert insert_opportunity(engine, win_probability=value) is not None
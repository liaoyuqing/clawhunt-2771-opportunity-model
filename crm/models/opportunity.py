"""crm_opportunity: the recruitment opportunity (pipeline) row.

Design notes
-------------
* Enum-like columns are VARCHAR(20) backed by ``crm.enums`` Python enums and an
  explicit CHECK constraint. No PostgreSQL named type is created, so adding a
  stage later is a data migration rather than an ``ALTER TYPE`` rewrite.
* Money is stored as ``bigint`` fen (1/100 currency unit); never float.
* ``stage = 'lost'`` requires ``lost_reason`` (CHECK), so a lost opportunity can
  never lose its reason, and ``win_probability`` is bounded to 0..100.
* Soft delete uses ``deleted_at``; no row is physically removed by the app.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from crm.db import Base
from crm.enums import (
    LOST_REASON_VALUES,
    MEMBERSHIP_TIER_VALUES,
    SPACE_TYPE_VALUES,
    STAGE_VALUES,
    LostReason,
    MembershipTier,
    OpportunityStage,
    SpaceType,
)
from crm.models.base import CommonColumns

# Constraint names are explicit so the migration, the database and the tests
# all refer to the same object. The SQL text below is duplicated verbatim in
# crm/migrations/versions/0002_crm_opportunity.py.
CHECK_STAGE_ENUM = "stage IN ('discovery', 'site_visit', 'proposal', 'negotiation', 'won', 'lost')"
CHECK_MEMBERSHIP_TIER_ENUM = "membership_tier IS NULL OR membership_tier IN ('flex', 'standard', 'premium', 'strategic')"
CHECK_SPACE_TYPE_ENUM = "space_type IS NULL OR space_type IN ('hot_desk', 'fixed_desk', 'private_office', 'suite')"
CHECK_LOST_REASON_ENUM = "lost_reason IS NULL OR lost_reason IN ('price', 'location', 'space', 'competitor', 'timing', 'other')"
CHECK_LOST_REASON_REQUIRED = "stage <> 'lost' OR lost_reason IS NOT NULL"
CHECK_WIN_PROBABILITY_RANGE = "win_probability IS NULL OR (win_probability >= 0 AND win_probability <= 100)"
CHECK_AMOUNT_NON_NEGATIVE = "expected_first_year_amount_fen IS NULL OR expected_first_year_amount_fen >= 0"
CHECK_SEATS_NON_NEGATIVE = "seats_needed IS NULL OR seats_needed >= 0"
CHECK_AREA_NON_NEGATIVE = "area_sqm IS NULL OR area_sqm >= 0"

CONSTRAINT_STAGE_ENUM = "ck_crm_opportunity_stage_enum"
CONSTRAINT_MEMBERSHIP_TIER_ENUM = "ck_crm_opportunity_membership_tier_enum"
CONSTRAINT_SPACE_TYPE_ENUM = "ck_crm_opportunity_space_type_enum"
CONSTRAINT_LOST_REASON_ENUM = "ck_crm_opportunity_lost_reason_enum"
CONSTRAINT_LOST_REASON_REQUIRED = "ck_crm_opportunity_stage_lost_requires_reason"
CONSTRAINT_WIN_PROBABILITY_RANGE = "ck_crm_opportunity_win_probability_range"
CONSTRAINT_AMOUNT_NON_NEGATIVE = "ck_crm_opportunity_amount_non_negative"
CONSTRAINT_SEATS_NON_NEGATIVE = "ck_crm_opportunity_seats_non_negative"
CONSTRAINT_AREA_NON_NEGATIVE = "ck_crm_opportunity_area_non_negative"

INDEX_ORG_STAGE_CLOSE = "ix_crm_opportunity_org_stage_close"
INDEX_ORG_OWNER_STAGE = "ix_crm_opportunity_org_owner_stage"
INDEX_ORG_COMPANY = "ix_crm_opportunity_org_company"


def _enum(enum_cls, allowed: tuple[str, ...]) -> SAEnum:
    """VARCHAR-backed enum column type, with the values validated on bind."""
    return SAEnum(
        enum_cls,
        native_enum=False,
        length=20,
        values_callable=lambda _: list(allowed),
        validate_strings=True,
        create_constraint=False,
        name=None,
    )


class Opportunity(CommonColumns, Base):
    """One row per recruitment opportunity in the pipeline."""

    __tablename__ = "crm_opportunity"
    __table_args__ = (
        CheckConstraint(CHECK_STAGE_ENUM, name=CONSTRAINT_STAGE_ENUM),
        CheckConstraint(CHECK_MEMBERSHIP_TIER_ENUM, name=CONSTRAINT_MEMBERSHIP_TIER_ENUM),
        CheckConstraint(CHECK_SPACE_TYPE_ENUM, name=CONSTRAINT_SPACE_TYPE_ENUM),
        CheckConstraint(CHECK_LOST_REASON_ENUM, name=CONSTRAINT_LOST_REASON_ENUM),
        CheckConstraint(CHECK_LOST_REASON_REQUIRED, name=CONSTRAINT_LOST_REASON_REQUIRED),
        CheckConstraint(CHECK_WIN_PROBABILITY_RANGE, name=CONSTRAINT_WIN_PROBABILITY_RANGE),
        CheckConstraint(CHECK_AMOUNT_NON_NEGATIVE, name=CONSTRAINT_AMOUNT_NON_NEGATIVE),
        CheckConstraint(CHECK_SEATS_NON_NEGATIVE, name=CONSTRAINT_SEATS_NON_NEGATIVE),
        CheckConstraint(CHECK_AREA_NON_NEGATIVE, name=CONSTRAINT_AREA_NON_NEGATIVE),
        Index(INDEX_ORG_STAGE_CLOSE, "org_id", "stage", "expected_close_date"),
        Index(INDEX_ORG_OWNER_STAGE, "org_id", "owner_user_id", "stage"),
        Index(INDEX_ORG_COMPANY, "org_id", "company_id"),
        {"comment": "Recruitment opportunity (pipeline) row"},
    )

    company_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("crm_company.id"),
        nullable=False,
    )
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("crm_lead.id"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    stage: Mapped[OpportunityStage] = mapped_column(
        _enum(OpportunityStage, STAGE_VALUES),
        nullable=False,
        default=OpportunityStage.DISCOVERY,
        server_default=text("'discovery'"),
    )
    stage_changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expected_first_year_amount_fen: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    membership_tier: Mapped[MembershipTier | None] = mapped_column(
        _enum(MembershipTier, MEMBERSHIP_TIER_VALUES), nullable=True
    )
    space_type: Mapped[SpaceType | None] = mapped_column(
        _enum(SpaceType, SPACE_TYPE_VALUES), nullable=True
    )
    seats_needed: Mapped[int | None] = mapped_column(Integer, nullable=True)
    area_sqm: Mapped[float | None] = mapped_column(Numeric(8, 2), nullable=True)
    expected_move_in_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    expected_close_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    win_probability: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    lost_reason: Mapped[LostReason | None] = mapped_column(
        _enum(LostReason, LOST_REASON_VALUES), nullable=True
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("crm_opportunity.id"),
        nullable=True,
    )

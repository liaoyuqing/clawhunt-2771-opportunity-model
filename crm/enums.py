"""Shared CRM enumerations.

These are plain Python enums: the columns that store them are VARCHAR with an
explicit CHECK constraint, so the database never needs a named PostgreSQL type
and an enum value can be widened later by a data migration instead of a type
rewrite. ``MembershipTier`` is the shared membership-tier enum reused by both
``crm_lead`` and ``crm_opportunity``.
"""

from __future__ import annotations

import enum


class StrEnum(str, enum.Enum):
    """Enum whose members compare equal to their stored string value."""

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.value


class MembershipTier(StrEnum):
    """Intent membership tier (shared by lead and opportunity)."""

    FLEX = "flex"
    STANDARD = "standard"
    PREMIUM = "premium"
    STRATEGIC = "strategic"


class OpportunityStage(StrEnum):
    """Sales stage of a recruitment opportunity."""

    DISCOVERY = "discovery"
    SITE_VISIT = "site_visit"
    PROPOSAL = "proposal"
    NEGOTIATION = "negotiation"
    WON = "won"
    LOST = "lost"


class SpaceType(StrEnum):
    """Space requirement type of the prospective member."""

    HOT_DESK = "hot_desk"
    FIXED_DESK = "fixed_desk"
    PRIVATE_OFFICE = "private_office"
    SUITE = "suite"


class LostReason(StrEnum):
    """Reason recorded when an opportunity is lost."""

    PRICE = "price"
    LOCATION = "location"
    SPACE = "space"
    COMPETITOR = "competitor"
    TIMING = "timing"
    OTHER = "other"


def values(enum_cls: type[StrEnum]) -> list[str]:
    """Return the stored string values of an enum, in declaration order."""
    return [member.value for member in enum_cls]


# Stored-value tuples shared by the models and the migration CHECK clauses.
STAGE_VALUES = tuple(values(OpportunityStage))
MEMBERSHIP_TIER_VALUES = tuple(values(MembershipTier))
SPACE_TYPE_VALUES = tuple(values(SpaceType))
LOST_REASON_VALUES = tuple(values(LostReason))

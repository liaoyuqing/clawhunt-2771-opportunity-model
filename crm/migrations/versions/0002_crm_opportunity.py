"""crm_opportunity: the recruitment opportunity table plus two back-references.

Creates the opportunity table with its CHECK constraints and the three
pipeline indexes, then adds the two foreign keys that point at it:

* ``crm_interaction.opportunity_id`` -> ``crm_opportunity.id``
* ``crm_lead.converted_opportunity_id`` -> ``crm_opportunity.id``

Both added columns are nullable and ``ON DELETE SET NULL``: deleting an
opportunity must not cascade into interactions or leads. The CHECK SQL text is
duplicated verbatim from crm/models/opportunity.py so the metadata and the
database stay in sync.

Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)

FK_INTERACTION_OPPORTUNITY = "fk_crm_interaction_opportunity_id_crm_opportunity"
FK_LEAD_CONVERTED_OPPORTUNITY = "fk_crm_lead_converted_opportunity_id_crm_opportunity"


def upgrade() -> None:
    """Create crm_opportunity and add the two back-reference foreign keys."""
    op.create_table(
        "crm_opportunity",
        sa.Column("id", UUID, server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("org_id", UUID, nullable=False),
        sa.Column("site_id", UUID, nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", UUID, nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("company_id", UUID, nullable=False),
        sa.Column("lead_id", UUID, nullable=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("owner_user_id", UUID, nullable=False),
        sa.Column(
            "stage",
            sa.String(20),
            server_default=sa.text("'discovery'"),
            nullable=False,
        ),
        sa.Column(
            "stage_changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expected_first_year_amount_fen", sa.BigInteger(), nullable=True),
        sa.Column("membership_tier", sa.String(20), nullable=True),
        sa.Column("space_type", sa.String(20), nullable=True),
        sa.Column("seats_needed", sa.Integer(), nullable=True),
        sa.Column("area_sqm", sa.Numeric(8, 2), nullable=True),
        sa.Column("expected_move_in_date", sa.Date(), nullable=True),
        sa.Column("expected_close_date", sa.Date(), nullable=True),
        sa.Column("win_probability", sa.SmallInteger(), nullable=True),
        sa.Column("lost_reason", sa.String(20), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("merged_into_id", UUID, nullable=True),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["crm_company.id"],
            name="fk_crm_opportunity_company_id_crm_company",
        ),
        sa.ForeignKeyConstraint(
            ["lead_id"],
            ["crm_lead.id"],
            name="fk_crm_opportunity_lead_id_crm_lead",
        ),
        sa.ForeignKeyConstraint(
            ["merged_into_id"],
            ["crm_opportunity.id"],
            name="fk_crm_opportunity_merged_into_id_crm_opportunity",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_crm_opportunity"),
        sa.CheckConstraint(
            "stage IN ('discovery', 'site_visit', 'proposal', 'negotiation', 'won', 'lost')",
            name="ck_crm_opportunity_stage_enum",
        ),
        sa.CheckConstraint(
            "membership_tier IS NULL OR membership_tier IN ('flex', 'standard', 'premium', 'strategic')",
            name="ck_crm_opportunity_membership_tier_enum",
        ),
        sa.CheckConstraint(
            "space_type IS NULL OR space_type IN ('hot_desk', 'fixed_desk', 'private_office', 'suite')",
            name="ck_crm_opportunity_space_type_enum",
        ),
        sa.CheckConstraint(
            "lost_reason IS NULL OR lost_reason IN ('price', 'location', 'space', 'competitor', 'timing', 'other')",
            name="ck_crm_opportunity_lost_reason_enum",
        ),
        sa.CheckConstraint(
            "stage <> 'lost' OR lost_reason IS NOT NULL",
            name="ck_crm_opportunity_stage_lost_requires_reason",
        ),
        sa.CheckConstraint(
            "win_probability IS NULL OR (win_probability >= 0 AND win_probability <= 100)",
            name="ck_crm_opportunity_win_probability_range",
        ),
        sa.CheckConstraint(
            "expected_first_year_amount_fen IS NULL OR expected_first_year_amount_fen >= 0",
            name="ck_crm_opportunity_amount_non_negative",
        ),
        sa.CheckConstraint(
            "seats_needed IS NULL OR seats_needed >= 0",
            name="ck_crm_opportunity_seats_non_negative",
        ),
        sa.CheckConstraint(
            "area_sqm IS NULL OR area_sqm >= 0",
            name="ck_crm_opportunity_area_non_negative",
        ),
        comment="Recruitment opportunity (pipeline) row",
    )
    op.create_index(
        "ix_crm_opportunity_org_stage_close",
        "crm_opportunity",
        ["org_id", "stage", "expected_close_date"],
    )
    op.create_index(
        "ix_crm_opportunity_org_owner_stage",
        "crm_opportunity",
        ["org_id", "owner_user_id", "stage"],
    )
    op.create_index(
        "ix_crm_opportunity_org_company",
        "crm_opportunity",
        ["org_id", "company_id"],
    )

    op.add_column(
        "crm_interaction",
        sa.Column("opportunity_id", UUID, nullable=True),
    )
    op.create_foreign_key(
        FK_INTERACTION_OPPORTUNITY,
        "crm_interaction",
        "crm_opportunity",
        ["opportunity_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.add_column(
        "crm_lead",
        sa.Column("converted_opportunity_id", UUID, nullable=True),
    )
    op.create_foreign_key(
        FK_LEAD_CONVERTED_OPPORTUNITY,
        "crm_lead",
        "crm_opportunity",
        ["converted_opportunity_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    """Drop the two back-references first, then the opportunity table."""
    op.drop_constraint(FK_LEAD_CONVERTED_OPPORTUNITY, "crm_lead", type_="foreignkey")
    op.drop_column("crm_lead", "converted_opportunity_id")
    op.drop_constraint(FK_INTERACTION_OPPORTUNITY, "crm_interaction", type_="foreignkey")
    op.drop_column("crm_interaction", "opportunity_id")
    op.drop_index("ix_crm_opportunity_org_company", table_name="crm_opportunity")
    op.drop_index("ix_crm_opportunity_org_owner_stage", table_name="crm_opportunity")
    op.drop_index("ix_crm_opportunity_org_stage_close", table_name="crm_opportunity")
    op.drop_table("crm_opportunity")

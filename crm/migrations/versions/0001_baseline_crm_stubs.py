"""Baseline CRM stubs: crm_company, crm_lead, crm_interaction.

These three tables belong to neighbouring CRM tickets. This repository carries a
minimal stand-in so the opportunity table can be built and migrated on its own,
and so ``alembic check`` can compare the full metadata. Replace 0001 with the
real baseline when the neighbouring tickets land; 0002 only depends on the three
table names and on ``crm_company.id``.

Revision ID: 0001
Revises:
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

UUID = postgresql.UUID(as_uuid=True)


def _common_columns() -> list[sa.Column]:
    """Platform-wide columns every business table carries."""
    return [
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
    ]


def upgrade() -> None:
    """Create the three stub tables."""
    op.create_table(
        "crm_company",
        *_common_columns(),
        sa.Column("name", sa.String(200), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_crm_company"),
    )

    op.create_table(
        "crm_lead",
        *_common_columns(),
        sa.Column("contact_name", sa.String(120), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_crm_lead"),
    )

    op.create_table(
        "crm_interaction",
        *_common_columns(),
        sa.Column("channel", sa.String(30), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_crm_interaction"),
    )


def downgrade() -> None:
    """Drop the three stub tables."""
    op.drop_table("crm_interaction")
    op.drop_table("crm_lead")
    op.drop_table("crm_company")

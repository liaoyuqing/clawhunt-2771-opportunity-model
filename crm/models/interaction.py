"""Interaction stub table plus the opportunity back-reference added by this migration."""

from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from crm.db import Base
from crm.models.base import CommonColumns


class Interaction(CommonColumns, Base):
    """Minimal interaction row; the opportunity pointer is added by migration 0002."""

    __tablename__ = "crm_interaction"

    channel: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # Added by migration 0002 together with its foreign key.
    opportunity_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("crm_opportunity.id", ondelete="SET NULL"),
        nullable=True,
    )

"""Lead stub table plus the back-reference added by this migration."""

from __future__ import annotations

import uuid

from sqlalchemy import ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from crm.db import Base
from crm.models.base import CommonColumns


class Lead(CommonColumns, Base):
    """Minimal lead row; owns no opportunity logic, only the converted pointer."""

    __tablename__ = "crm_lead"

    contact_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Added by migration 0002 together with its foreign key. use_alter breaks the
    # metadata cycle with crm_opportunity.lead_id, which points back here.
    converted_opportunity_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("crm_opportunity.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )

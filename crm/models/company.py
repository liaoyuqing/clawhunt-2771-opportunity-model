"""Member company stub table (owned by the CRM account ticket, kept minimal here)."""

from __future__ import annotations

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from crm.db import Base
from crm.models.base import CommonColumns


class Company(CommonColumns, Base):
    """Referenced by crm_opportunity.company_id; a stub in this ticket."""

    __tablename__ = "crm_company"

    name: Mapped[str] = mapped_column(String(200), nullable=False)

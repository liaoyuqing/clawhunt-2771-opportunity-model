"""ORM models for the CRM core objects."""

from crm.models.base import CommonColumns
from crm.models.company import Company
from crm.models.interaction import Interaction
from crm.models.lead import Lead
from crm.models.opportunity import Opportunity

__all__ = ["CommonColumns", "Company", "Interaction", "Lead", "Opportunity"]

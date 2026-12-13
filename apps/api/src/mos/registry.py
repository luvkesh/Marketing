"""Imports every ORM model so ``Base.metadata`` is complete (Alembic, tests)."""

from mos.audit import models as audit_models
from mos.iam import models as iam_models
from mos.tenancy import models as tenancy_models

__all__ = ["audit_models", "iam_models", "tenancy_models"]

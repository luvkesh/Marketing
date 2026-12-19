"""What voice of customer stores (growth backlog G.8.1; DATABASE_SCHEMA.md).

- ``voc_theme``: one theme the brand wants counted, as a few words or phrases (``terms``)
  a customer's message is matched to in code. Archived, never deleted.
"""

from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

MAX_THEMES: Final = 30
MAX_TERMS: Final = 10
MAX_TERM: Final = 40


class VocTheme(IdMixin, TimestampMixin, Base):
    __tablename__ = "voc_theme"
    __table_args__ = (
        brand_fk(),
        CheckConstraint("char_length(name) BETWEEN 1 AND 60", name="name_length"),
        CheckConstraint(f"cardinality(terms) BETWEEN 1 AND {MAX_TERMS}", name="terms_count"),
        CheckConstraint("(archived_at IS NULL) = (archived_by IS NULL)", name="archived_together"),
        # One active theme per name and brand.
        Index(
            "uq_voc_theme_active_name",
            "brand_id",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    name: Mapped[str] = mapped_column(String(60))
    terms: Mapped[list[str]] = mapped_column(ARRAY(String(MAX_TERM)))
    created_by: Mapped[UUID] = mapped_column(ForeignKey("app_user.id"))
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archived_by: Mapped[UUID | None] = mapped_column(ForeignKey("app_user.id"))

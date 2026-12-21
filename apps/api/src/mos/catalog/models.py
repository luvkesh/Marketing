from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

AVAILABILITY = ("in_stock", "limited", "out_of_stock", "preorder", "discontinued", "not_applicable")


class Product(IdMixin, TimestampMixin, Base):
    """Prices and costs are integer minor units with an explicit currency (ADR-010)."""

    __tablename__ = "product"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("brand_id", "sku"),
        CheckConstraint(f"availability IN {AVAILABILITY}", name="availability"),
        CheckConstraint("price_minor IS NULL OR price_minor >= 0", name="price_non_negative"),
        CheckConstraint(
            "unit_cost_minor IS NULL OR unit_cost_minor >= 0", name="cost_non_negative"
        ),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_iso"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID] = mapped_column(index=True)
    sku: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(300))
    category: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    currency: Mapped[str] = mapped_column(String(3))
    price_minor: Mapped[int | None] = mapped_column(BigInteger)
    unit_cost_minor: Mapped[int | None] = mapped_column(BigInteger)
    availability: Mapped[str] = mapped_column(String(20), default="not_applicable")
    inventory_source: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20), default="active")


class Market(IdMixin, TimestampMixin, Base):
    __tablename__ = "market"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("brand_id", "country", "region"),
        UniqueConstraint("organization_id", "brand_id", "id"),
        CheckConstraint("country ~ '^[A-Z]{2}$'", name="country_iso"),
        CheckConstraint("cardinality(places) <= 50", name="places_count"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_iso"),
        CheckConstraint("status IN ('active', 'planned', 'paused', 'exited')", name="status"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID] = mapped_column(index=True)
    country: Mapped[str] = mapped_column(String(2))
    region: Mapped[str] = mapped_column(String(100), default="")
    # States and cities inside the country (``mos.core.places``); none: the whole country.
    places: Mapped[list[str]] = mapped_column(ARRAY(String(100)), default=list)
    # The brand languages its content is written in (``mos.languages.models.LANGUAGES``, for
    # market versions); older rows may hold other words.
    languages: Mapped[list[str]] = mapped_column(ARRAY(String(16)), default=list)
    currency: Mapped[str] = mapped_column(String(3))
    status: Mapped[str] = mapped_column(String(20), default="active")


class Competitor(IdMixin, TimestampMixin, Base):
    __tablename__ = "competitor"
    __table_args__ = (brand_fk(), UniqueConstraint("brand_id", "name"))

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID] = mapped_column(index=True)
    name: Mapped[str] = mapped_column(String(200))
    domains: Mapped[list[str]] = mapped_column(ARRAY(String(253)), default=list)
    social_handles: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    notes: Mapped[str | None] = mapped_column(Text)


AD_PLATFORMS = ("meta_ads", "google_ads")


class AdAccountDetail(IdMixin, TimestampMixin, Base):
    """The brand's own ad accounts, as the company gives them during setup (backlog 1.4.6).

    Only identifiers, never a password or token: the live connection is made later through
    the platform's own sign-in, and these say which accounts it is for. ``account_ref`` is
    the Meta ad account ID without ``act_``, or the 10-digit Google Ads customer ID;
    ``manager_ref`` is the Meta business portfolio ID or the Google Ads manager account ID.
    """

    __tablename__ = "ad_account_detail"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("brand_id", "platform", "account_ref"),
        CheckConstraint(f"platform IN {AD_PLATFORMS}", name="platform"),
        CheckConstraint("account_ref ~ '^[0-9]+$'", name="account_ref_digits"),
        CheckConstraint(
            "manager_ref IS NULL OR manager_ref ~ '^[0-9]+$'", name="manager_ref_digits"
        ),
        CheckConstraint("currency IS NULL OR currency ~ '^[A-Z]{3}$'", name="currency_iso"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID] = mapped_column(index=True)
    platform: Mapped[str] = mapped_column(String(20))
    account_ref: Mapped[str] = mapped_column(String(20))
    manager_ref: Mapped[str | None] = mapped_column(String(20))
    display_name: Mapped[str | None] = mapped_column(String(200))
    currency: Mapped[str | None] = mapped_column(String(3))
    notes: Mapped[str | None] = mapped_column(Text)

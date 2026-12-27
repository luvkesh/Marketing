"""First-party orders and conversions (backlog 7.6.1, OD-19).

- ``customer_order``: one order a brand took (``order`` is an SQL keyword). Value, refunds
  and margin are integer minor units in the order's currency. Its customer is a keyed hash
  (``customer_ref``) under the organization's customer reference key in the vault; the
  email address or phone number it came from is never stored.
- ``order_refund``: one refund of an order, once per refund id; the order's
  ``refunded_minor`` is their sum and never passes its value.
- ``conversion``: one first-party conversion that is not an order (a lead, a sign-up), with
  a value only when the brand gives one.

``dedup_key`` is unique per organization: the same order or conversion sent again, by the
signed API or in a file, is found by it and counts once. Inbound data, not a side effect:
it does not go through the Action Gateway, and every write is audited.
"""

from datetime import datetime
from typing import Final
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ColumnElement,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    case,
    cast,
    exists,
    func,
    or_,
    select,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from mos.core.db import Base, IdMixin, TimestampMixin, brand_fk

SOURCES = ("api", "csv", "demo")
# An order may also be a payment recorded against a tracked payment link (backlog P.1.2).
ORDER_SOURCES = (*SOURCES, "paylink")
REALMS = ("live", "demo", "test")
MAX_EXTERNAL_ID = 200
MAX_MINOR = 10**15
MAX_REFERRAL_CODE = 40
REFERRAL_CODE = r"^[A-Z0-9][A-Z0-9-]*$"


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class CustomerOrder(IdMixin, TimestampMixin, Base):
    __tablename__ = "customer_order"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("organization_id", "dedup_key"),
        Index(
            "ix_customer_order_window", "organization_id", "brand_id", "data_realm", "ordered_at"
        ),
        CheckConstraint(_in("source", ORDER_SOURCES), name="source_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint("source <> 'demo' OR data_realm = 'demo'", name="demo_is_demo"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_format"),
        CheckConstraint(f"value_minor BETWEEN 0 AND {MAX_MINOR}", name="value_range"),
        CheckConstraint("refunded_minor BETWEEN 0 AND value_minor", name="refunds_within_value"),
        CheckConstraint(
            f"margin_minor IS NULL OR margin_minor BETWEEN -{MAX_MINOR} AND {MAX_MINOR}",
            name="margin_range",
        ),
        CheckConstraint("length(external_id) > 0", name="external_id_given"),
        CheckConstraint(
            f"referral_code IS NULL OR referral_code ~ '{REFERRAL_CODE}'",
            name="referral_code_format",
        ),
        Index(
            "ix_customer_order_referral",
            "brand_id",
            "referral_code",
            postgresql_where=text("referral_code IS NOT NULL"),
        ),
        # A contact's orders, found by the references of their email address and phone
        # number (mos.leads.timeline, lead-score@2).
        Index(
            "ix_customer_order_customer",
            "brand_id",
            "customer_ref",
            "ordered_at",
            postgresql_where=text("customer_ref IS NOT NULL"),
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    source: Mapped[str] = mapped_column(String(10))
    # The brand's own id for the order (its shop or booking system's).
    external_id: Mapped[str] = mapped_column(String(MAX_EXTERNAL_ID))
    # SHA-256 of the kind, brand and external id.
    dedup_key: Mapped[str] = mapped_column(String(64))
    # SHA-256 of what may not change once received (when, currency, value, margin, customer):
    # the same id with other content is refused rather than counted again.
    content_hash: Mapped[str] = mapped_column(String(64))
    ordered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    currency: Mapped[str] = mapped_column(String(3))
    value_minor: Mapped[int] = mapped_column(BigInteger)
    refunded_minor: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    # Only where the brand gives it; NULL is unknown, never zero.
    margin_minor: Mapped[int | None] = mapped_column(BigInteger)
    customer_ref: Mapped[str | None] = mapped_column(String(64))
    # The referral code the customer used (upper case), kept as first received (H.2.2);
    # ``mos.customers.referrals`` matches it to a programme.
    referral_code: Mapped[str | None] = mapped_column(String(MAX_REFERRAL_CODE))
    data_realm: Mapped[str] = mapped_column(String(10))
    # The ingestion key that sent it (vault_secret), or the person who imported it.
    received_with: Mapped[UUID | None]
    imported_by: Mapped[UUID | None]


def refunded_by(end: datetime | None) -> ColumnElement[int]:
    """What the order was refunded before ``end``: every refund when ``end`` is None. Totals
    of full days pass the start of today, so a refund made today does not change them yet,
    while a later refund of an older order still counts against that order's window."""
    o = CustomerOrder
    if end is None:
        return o.refunded_minor.expression
    made = (
        select(func.sum(OrderRefund.amount_minor))
        .where(
            OrderRefund.organization_id == o.organization_id,
            OrderRefund.order_id == o.id,
            OrderRefund.refunded_at < end,
        )
        .correlate(o)
        .scalar_subquery()
    )
    return cast(func.coalesce(made, 0), BigInteger)


def kept_margin(refunded: ColumnElement[int] | None = None) -> ColumnElement[int]:
    """The order's margin after refunds (``refunded``, every refund by default), in
    proportion to the part refunded (a refund of a quarter of the order takes a quarter of
    its margin), rounded to a minor unit. ``NULL`` when the order gives no margin."""
    o = CustomerOrder
    gone = o.refunded_minor if refunded is None else refunded
    share = cast(o.margin_minor, Numeric) * (o.value_minor - gone) / o.value_minor
    return case(
        (o.value_minor == 0, o.margin_minor),
        else_=cast(func.round(share), BigInteger),
    )


class OrderRefund(IdMixin, Base):
    __tablename__ = "order_refund"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "order_id"],
            ["customer_order.organization_id", "customer_order.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("order_id", "external_id"),
        CheckConstraint(f"amount_minor BETWEEN 1 AND {MAX_MINOR}", name="amount_range"),
        CheckConstraint("length(external_id) > 0", name="external_id_given"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    order_id: Mapped[UUID]
    external_id: Mapped[str] = mapped_column(String(MAX_EXTERNAL_ID))
    amount_minor: Mapped[int] = mapped_column(BigInteger)
    refunded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class Conversion(IdMixin, Base):
    __tablename__ = "conversion"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("organization_id", "dedup_key"),
        Index("ix_conversion_window", "organization_id", "brand_id", "data_realm", "occurred_at"),
        CheckConstraint(_in("source", SOURCES), name="source_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint("source <> 'demo' OR data_realm = 'demo'", name="demo_is_demo"),
        CheckConstraint("name ~ '^[a-z][a-z0-9_]*$'", name="name_format"),
        CheckConstraint("(value_minor IS NULL) = (currency IS NULL)", name="value_has_currency"),
        CheckConstraint("currency IS NULL OR currency ~ '^[A-Z]{3}$'", name="currency_format"),
        CheckConstraint(
            f"value_minor IS NULL OR value_minor BETWEEN 0 AND {MAX_MINOR}", name="value_range"
        ),
        CheckConstraint("length(external_id) > 0", name="external_id_given"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    source: Mapped[str] = mapped_column(String(10))
    external_id: Mapped[str] = mapped_column(String(MAX_EXTERNAL_ID))
    dedup_key: Mapped[str] = mapped_column(String(64))
    content_hash: Mapped[str] = mapped_column(String(64))
    # What happened, in the brand's words: lead, signup, booking_request and so on
    name: Mapped[str] = mapped_column(String(60))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    value_minor: Mapped[int | None] = mapped_column(BigInteger)
    currency: Mapped[str | None] = mapped_column(String(3))
    customer_ref: Mapped[str | None] = mapped_column(String(64))
    data_realm: Mapped[str] = mapped_column(String(10))
    received_with: Mapped[UUID | None]
    imported_by: Mapped[UUID | None]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


MODELS = ("first_touch", "last_touch", "linear")
MAX_TOUCHPOINTS = 20


class OrderTouchpoint(IdMixin, Base):
    """Where an order's customer came from, as the brand's systems sent it with the order
    (backlog 7.6.2): its UTM values and click id, the channel they name, and our campaign
    and content when the link was ours (``mos.commerce.utm``). Kept as first received."""

    __tablename__ = "order_touchpoint"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "order_id"],
            ["customer_order.organization_id", "customer_order.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("order_id", "position"),
        Index("ix_order_touchpoint_campaign", "organization_id", "campaign_ref"),
        CheckConstraint(f"position BETWEEN 0 AND {MAX_TOUCHPOINTS - 1}", name="position_range"),
        CheckConstraint(
            "click_id_kind IS NULL OR click_id_kind IN ('gclid', 'fbclid')", name="click_kind"
        ),
        CheckConstraint("(click_id_kind IS NULL) = (click_id IS NULL)", name="click_id_given"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    order_id: Mapped[UUID]
    # Oldest first.
    position: Mapped[int]
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    utm_source: Mapped[str | None] = mapped_column(String(200))
    utm_medium: Mapped[str | None] = mapped_column(String(200))
    utm_campaign: Mapped[str | None] = mapped_column(String(200))
    utm_content: Mapped[str | None] = mapped_column(String(200))
    utm_term: Mapped[str | None] = mapped_column(String(200))
    click_id_kind: Mapped[str | None] = mapped_column(String(10))
    click_id: Mapped[str | None] = mapped_column(String(200))
    channel: Mapped[str] = mapped_column(String(40))
    # Our campaign and content ids, when the link was tagged by us (``mos-<uuid>``).
    campaign_ref: Mapped[UUID | None]
    content_ref: Mapped[UUID | None]


class AttributionRecord(IdMixin, Base):
    """One touchpoint's share of one order under one model (backlog 7.6.2): ``share_num``
    over ``share_den`` of the order. Money is not stored: a report splits each order's net
    value (after refunds, as it stands) by these shares in whole minor units, so a later
    refund needs no recalculation. An order without a touchpoint in the lookback window has
    no record and is reported as unattributed."""

    __tablename__ = "attribution_record"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "order_id"],
            ["customer_order.organization_id", "customer_order.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["organization_id", "touchpoint_id"],
            ["order_touchpoint.organization_id", "order_touchpoint.id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("order_id", "model", "touchpoint_id"),
        Index("ix_attribution_record_model", "organization_id", "brand_id", "model"),
        CheckConstraint(_in("model", MODELS), name="model_valid"),
        CheckConstraint("share_num >= 1 AND share_den >= share_num", name="share_valid"),
        CheckConstraint("lookback_days BETWEEN 1 AND 90", name="lookback_range"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    order_id: Mapped[UUID]
    touchpoint_id: Mapped[UUID]
    model: Mapped[str] = mapped_column(String(20))
    share_num: Mapped[int]
    share_den: Mapped[int]
    # The method and window it was made with (``attribution@1``, 30 days).
    method: Mapped[str] = mapped_column(String(30))
    lookback_days: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class AttributionSetting(IdMixin, TimestampMixin, Base):
    """A brand's attribution settings: the share of orders that must have a touchpoint
    before an even split (linear) is shown at all."""

    __tablename__ = "attribution_setting"
    __table_args__ = (
        brand_fk(),
        UniqueConstraint("organization_id", "brand_id"),
        CheckConstraint("linear_min_coverage_percent BETWEEN 0 AND 100", name="coverage_range"),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    linear_min_coverage_percent: Mapped[int]
    updated_by: Mapped[UUID | None]


CHECKOUT_STATUSES = ("open", "recovered", "expired")


class Checkout(IdMixin, TimestampMixin, Base):
    """A booking or checkout someone started and may not have finished (backlog H.3.1), as
    the brand's systems sent it (signed API). Its customer is a keyed reference, and the
    brand's contact with the same email address or phone number is linked when one exists;
    the address itself is not kept here. An order from the same customer after it started
    marks it ``recovered`` (``mos.recovery``)."""

    __tablename__ = "checkout"
    __table_args__ = (
        brand_fk(),
        ForeignKeyConstraint(
            ["organization_id", "brand_id", "contact_id"],
            ["contact.organization_id", "contact.brand_id", "contact.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "recovered_order_id"],
            ["customer_order.organization_id", "customer_order.id"],
        ),
        UniqueConstraint("organization_id", "id"),
        UniqueConstraint("organization_id", "brand_id", "id"),
        UniqueConstraint("organization_id", "dedup_key"),
        Index("ix_checkout_open", "brand_id", "status", "started_at"),
        Index("ix_checkout_customer", "brand_id", "customer_ref", "started_at"),
        CheckConstraint(_in("source", SOURCES), name="source_valid"),
        CheckConstraint(_in("data_realm", REALMS), name="realm_valid"),
        CheckConstraint(_in("status", CHECKOUT_STATUSES), name="status_valid"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="currency_format"),
        CheckConstraint(f"value_minor BETWEEN 0 AND {MAX_MINOR}", name="value_range"),
        CheckConstraint("length(external_id) > 0", name="external_id_given"),
        CheckConstraint("resume_url IS NULL OR resume_url ~ '^https://'", name="resume_https"),
        CheckConstraint(
            "(status = 'recovered') = (recovered_order_id IS NOT NULL)", name="recovered_order"
        ),
    )

    organization_id: Mapped[UUID] = mapped_column(index=True)
    brand_id: Mapped[UUID]
    source: Mapped[str] = mapped_column(String(10))
    external_id: Mapped[str] = mapped_column(String(MAX_EXTERNAL_ID))
    dedup_key: Mapped[str] = mapped_column(String(64))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    currency: Mapped[str] = mapped_column(String(3))
    value_minor: Mapped[int] = mapped_column(BigInteger)
    # What was in it, in the brand's words (e.g. "Delhi to Goa, 2 adults"), at most 200.
    summary: Mapped[str | None] = mapped_column(String(200))
    resume_url: Mapped[str | None] = mapped_column(String(2000))
    customer_ref: Mapped[str | None] = mapped_column(String(64))
    contact_id: Mapped[UUID | None]
    status: Mapped[str] = mapped_column(String(10), default="open")
    recovered_order_id: Mapped[UUID | None]
    recovered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    data_realm: Mapped[str] = mapped_column(String(10))
    received_with: Mapped[UUID | None]


# The refund id a payment-link payment recorded by mistake gets when it is undone
# (``mos.paylinks.payments.undo``). Such an order was never a sale, so it is not a refund
# either: ``counted()`` leaves it out of orders, sales, refunds and customers (w1-2).
UNDONE_REFUND_ID: Final = "undone"


def counted(order: type[CustomerOrder] = CustomerOrder) -> ColumnElement[bool]:
    """True for an order that counts: every order but a payment-link payment undone as a
    mistake. Add it to every query that counts or lists orders."""
    return or_(
        order.source != "paylink",
        ~exists().where(
            OrderRefund.organization_id == order.organization_id,
            OrderRefund.order_id == order.id,
            OrderRefund.external_id == UNDONE_REFUND_ID,
        ),
    )

"""second step codes by text and WhatsApp

A person's own phone numbers for sign-in codes (``user_second_step_phone``, one per channel)
and the one-time codes sent to them (``second_step_challenge``). Both belong to a person, not
an organization: row-level security shows a row only to its own person
(``user_id = mos_current_user()``). Codes are stored as keyed hashes, never as text.

Revision ID: 0355
Revises: 0315
"""

import sqlalchemy as sa
from alembic import op

from mos.core.rls import grant_dml, ident

revision = "0355"
down_revision = "0315"
branch_labels = None
depends_on = None

_TABLES = ("user_second_step_phone", "second_step_challenge")


def _own_rows(table: str) -> None:
    table = ident(table)
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")  # nosemgrep
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")  # nosemgrep
    op.execute(  # nosemgrep
        f"CREATE POLICY own_rows ON {table} "
        "USING (user_id = mos_current_user()) WITH CHECK (user_id = mos_current_user())"
    )


def upgrade() -> None:
    op.create_table(
        "user_second_step_phone",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(10), nullable=False),
        sa.Column("phone_e164", sa.String(16), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_user_second_step_phone"),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["app_user.id"],
            ondelete="CASCADE",
            name="fk_user_second_step_phone_user_id_app_user",
        ),
        sa.UniqueConstraint("user_id", "channel", name="uq_user_second_step_phone_user_id_channel"),
        sa.CheckConstraint(
            "channel IN ('sms', 'whatsapp')", name="ck_user_second_step_phone_channel_valid"
        ),
        sa.CheckConstraint(
            "phone_e164 ~ '^\\+[1-9][0-9]+$' AND length(phone_e164) BETWEEN 8 AND 16",
            name="ck_user_second_step_phone_phone_valid",
        ),
    )
    op.create_table(
        "second_step_challenge",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("purpose", sa.String(10), nullable=False),
        sa.Column("channel", sa.String(10), nullable=False),
        sa.Column("phone_e164", sa.String(16), nullable=True),
        # HMAC-SHA256 of the code (sms, whatsapp); the provider's challenge id for "app".
        sa.Column("code_hash", sa.String(64), nullable=True),
        sa.Column("provider_challenge_id", sa.String(100), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_second_step_challenge"),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["app_user.id"],
            ondelete="CASCADE",
            name="fk_second_step_challenge_user_id_app_user",
        ),
        sa.CheckConstraint(
            "purpose IN ('sign_in', 'enrol')", name="ck_second_step_challenge_purpose_valid"
        ),
        sa.CheckConstraint(
            "channel IN ('app', 'sms', 'whatsapp')", name="ck_second_step_challenge_channel_valid"
        ),
        sa.CheckConstraint(
            "(channel = 'app') = (provider_challenge_id IS NOT NULL) "
            "AND (channel = 'app') = (code_hash IS NULL)",
            name="ck_second_step_challenge_secret_matches_channel",
        ),
        sa.CheckConstraint("attempts >= 0", name="ck_second_step_challenge_attempts_valid"),
    )
    op.create_index(
        "ix_second_step_challenge_user_id_created_at",
        "second_step_challenge",
        ["user_id", "created_at"],
    )
    for table in _TABLES:
        _own_rows(table)
    grant_dml("user_second_step_phone")
    grant_dml("second_step_challenge", delete=False)


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.drop_table(table)

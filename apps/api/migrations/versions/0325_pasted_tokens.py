"""pasted platform tokens in the vault

Some platforms connect with a token the person pastes instead of an OAuth sign-in (a
Mastodon access token, a Discord webhook link; mos.integrations.token_sign_in). Such a token
is sealed in ``integration_credential`` like an OAuth grant, as kind ``api_token``: it has no
refresh token and no known expiry.

Revision ID: 0325
Revises: 0340
"""

from alembic import op

revision = "0325"
down_revision = "0340"
branch_labels = None
depends_on = None

NAME = "ck_integration_credential_kind_valid"


def upgrade() -> None:
    op.drop_constraint(op.f(NAME), "integration_credential", type_="check")
    op.create_check_constraint(
        op.f(NAME), "integration_credential", "kind IN ('oauth2', 'api_token')"
    )


def downgrade() -> None:
    # A pasted token cannot be kept as an OAuth grant: those accounts must connect again.
    op.execute(
        "UPDATE integration_account SET credential_id = NULL, status = 'expired' "
        "WHERE credential_id IN (SELECT id FROM integration_credential WHERE kind = 'api_token')"
    )
    op.execute(
        "UPDATE integration_sign_in SET credential_id = NULL, status = 'expired' "
        "WHERE credential_id IN (SELECT id FROM integration_credential WHERE kind = 'api_token')"
    )
    op.execute("DELETE FROM integration_credential WHERE kind = 'api_token'")
    op.drop_constraint(op.f(NAME), "integration_credential", type_="check")
    op.create_check_constraint(op.f(NAME), "integration_credential", "kind IN ('oauth2')")

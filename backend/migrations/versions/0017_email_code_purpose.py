"""Separate verification-code purposes so password reset codes stay isolated."""

import sqlalchemy as sa
from alembic import op

revision = "0017_email_code_purpose"
down_revision = "0016_article_feed"
branch_labels = depends_on = None


def upgrade():
    op.add_column(
        "email_verification_codes",
        sa.Column("purpose", sa.String(16), nullable=False, server_default="register"),
    )
    op.create_index(
        "ix_email_code_purpose_lookup",
        "email_verification_codes",
        ["email", "purpose", "created_at"],
    )


def downgrade():
    op.drop_index("ix_email_code_purpose_lookup", table_name="email_verification_codes")
    op.drop_column("email_verification_codes", "purpose")

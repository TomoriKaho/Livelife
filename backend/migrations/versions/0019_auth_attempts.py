"""Shared authentication admission and failure cooldown buckets."""

import sqlalchemy as sa
from alembic import op

revision = "0019_auth_attempts"
down_revision = "0018_merge_account_profile"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "auth_attempt_buckets",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("short_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("short_attempts", sa.Integer(), nullable=False),
        sa.Column("blocked_until", sa.DateTime(timezone=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_auth_attempt_buckets_updated_at", "auth_attempt_buckets", ["updated_at"])


def downgrade():
    op.drop_table("auth_attempt_buckets")

"""Persist the built-in avatar selection for account profiles."""

import sqlalchemy as sa
from alembic import op

revision = "0017_profile_avatar"
down_revision = "0016_article_feed"
branch_labels = depends_on = None


def upgrade():
    op.add_column(
        "user_profiles",
        sa.Column("avatar_id", sa.String(32), nullable=False, server_default="student"),
    )


def downgrade():
    op.drop_column("user_profiles", "avatar_id")

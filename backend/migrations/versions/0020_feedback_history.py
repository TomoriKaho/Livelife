"""Separate user-visible feedback progress from private processing audit."""

import sqlalchemy as sa
from alembic import op

revision = "0020_feedback_history"
down_revision = "0019_auth_attempts"
branch_labels = depends_on = None


def upgrade():
    op.add_column("user_feedback", sa.Column("public_note", sa.String(1000)))
    op.add_column("user_feedback", sa.Column("updated_at", sa.DateTime(timezone=True)))
    op.add_column("feedback_events", sa.Column("public_note", sa.String(1000)))


def downgrade():
    op.drop_column("feedback_events", "public_note")
    op.drop_column("user_feedback", "updated_at")
    op.drop_column("user_feedback", "public_note")

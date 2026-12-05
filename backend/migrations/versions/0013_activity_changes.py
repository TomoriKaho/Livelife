"""Calendar precision and evidence-bearing activity revisions."""

import sqlalchemy as sa
from alembic import op

revision = "0013_activity_changes"
down_revision = "0012_article_activities"
branch_labels = depends_on = None


def upgrade():
    for column in (
        sa.Column("activity_end_date", sa.Date()),
        sa.Column("activity_all_day", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("activity_status", sa.String(24), nullable=False, server_default="scheduled"),
        sa.Column("activity_revision", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("activity_changed_at", sa.DateTime(timezone=True)),
    ):
        op.add_column("information_items", column)
    op.create_table(
        "activity_changes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("activity_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("before", sa.JSON(), nullable=False),
        sa.Column("after", sa.JSON(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("announced_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("actor", sa.String(200), nullable=False),
        sa.Column("reason", sa.String(1000), nullable=False),
        sa.UniqueConstraint("activity_id", "revision", name="uq_activity_change_revision"),
    )
    op.create_index("ix_activity_changes_activity_id", "activity_changes", ["activity_id"])


def downgrade():
    if not op.get_context().as_sql and op.get_bind().scalar(
        sa.text(
            "SELECT (SELECT COUNT(*) FROM activity_changes) "
            "+ (SELECT COUNT(*) FROM source_articles)"
        )
    ):
        raise RuntimeError("Managed articles or changes exist; restore a pre-split backup instead")
    op.drop_table("activity_changes")
    for name in (
        "activity_changed_at",
        "activity_revision",
        "activity_status",
        "activity_all_day",
        "activity_end_date",
    ):
        op.drop_column("information_items", name)

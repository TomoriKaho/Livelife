"""Merge feedback/retrieval heads and add article/activity identity without rewriting old IDs."""

import sqlalchemy as sa
from alembic import op

revision = "0012_article_activities"
down_revision = ("0011_merge_processing_retrieval", "0011_user_feedback")
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "information_items",
        sa.Column("record_kind", sa.String(16), nullable=False, server_default="legacy"),
    )
    op.add_column(
        "information_items",
        sa.Column("available", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_table(
        "source_articles",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("platform", sa.String(64), nullable=False),
        sa.Column("source_id", sa.String(255), nullable=False),
        sa.Column(
            "information_id",
            sa.Uuid(),
            sa.ForeignKey("information_items.id", ondelete="RESTRICT"),
            nullable=False,
            unique=True,
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("platform", "source_id", name="uq_source_article"),
    )
    op.create_table(
        "activities",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("facts", sa.JSON(), nullable=False),
        sa.Column("available", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "activity_sources",
        sa.Column("activity_id", sa.Uuid(), sa.ForeignKey("activities.id"), primary_key=True),
        sa.Column("article_id", sa.Uuid(), sa.ForeignKey("source_articles.id"), primary_key=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
    )
    op.create_index("ix_activity_source_article", "activity_sources", ["article_id"])


def downgrade():
    # Old readers cannot represent derived/inactive identities. A blind downgrade
    # would expose withdrawn events; restore a compatible backup instead.
    if not op.get_context().as_sql and op.get_bind().scalar(
        sa.text("SELECT COUNT(*) FROM source_articles")
    ):
        raise RuntimeError("Cannot downgrade managed articles; restore a pre-split backup")
    op.drop_table("activity_sources")
    op.drop_table("activities")
    op.drop_table("source_articles")
    op.drop_column("information_items", "available")
    op.drop_column("information_items", "record_kind")

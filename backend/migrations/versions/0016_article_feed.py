"""Article bookmarks and linkage to existing internal Agent jobs."""

import sqlalchemy as sa
from alembic import op

revision = "0016_article_feed"
down_revision = "0015_personalization"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "article_favorites",
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("information_id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("title", sa.String(500)),
        sa.Column("platform", sa.String(64), nullable=False),
        sa.Column("source_name", sa.String(500)),
        sa.Column("source_url", sa.Text()),
        sa.Column("published_at", sa.DateTime(timezone=True)),
    )
    op.create_index(
        "ix_article_favorites_owner_created",
        "article_favorites",
        ["user_id", "created_at", "information_id"],
    )
    op.create_table(
        "content_processing_links",
        sa.Column(
            "information_id",
            sa.Uuid(),
            sa.ForeignKey("information_items.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
    )
    op.create_index("ix_content_processing_links_job_id", "content_processing_links", ["job_id"])
    op.execute(
        "INSERT INTO content_processing_links (information_id, fingerprint, job_id) "
        "SELECT information_id, fingerprint, job_id FROM content_classifications"
    )


def downgrade():
    op.drop_table("content_processing_links")
    op.drop_table("article_favorites")

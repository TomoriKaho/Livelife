"""Track permitted poster originals without exposing local paths in public APIs."""

import sqlalchemy as sa
from alembic import op

revision = "0021_poster_media"
down_revision = "0020_feedback_history"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "poster_assets",
        sa.Column("sha256", sa.String(64), primary_key=True),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("format", sa.String(8), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("deletion_reason", sa.String(1000)),
    )
    op.create_table(
        "poster_sources",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column(
            "asset_sha256", sa.String(64), sa.ForeignKey("poster_assets.sha256"), nullable=False
        ),
        sa.Column("image_url", sa.String(4096)),
        sa.Column("source", sa.JSON(), nullable=False),
        sa.Column("authorization", sa.String(1000), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )
    for column in ("asset_sha256", "image_url", "fetched_at"):
        op.create_index(f"ix_poster_sources_{column}", "poster_sources", [column])


def downgrade():
    op.drop_table("poster_sources")
    op.drop_table("poster_assets")

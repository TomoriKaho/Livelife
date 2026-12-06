"""Account preferences, classified public content and durable application inbox."""

import sqlalchemy as sa
from alembic import op

revision = "0015_personalization"
down_revision = "0014_merge_calendar_indoor"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "user_preferences",
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "content_classifications",
        sa.Column(
            "information_id",
            sa.Uuid(),
            sa.ForeignKey("information_items.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("job_id", sa.Uuid(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "user_notices",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("key", sa.String(240), nullable=False),
        sa.Column("information_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("deliver_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True)),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("user_id", "key", name="uq_user_notice_key"),
    )
    for name in ("user_id", "information_id", "deliver_at"):
        op.create_index(f"ix_user_notices_{name}", "user_notices", [name])
    # Existing development accounts need not repeat first-registration onboarding.
    op.execute(
        sa.text(
            "INSERT INTO user_preferences (user_id, data, updated_at) "
            "SELECT id, '{\"onboarding_completed\": true}', CURRENT_TIMESTAMP FROM users"
        )
    )


def downgrade():
    op.drop_table("user_notices")
    op.drop_table("content_classifications")
    op.drop_table("user_preferences")

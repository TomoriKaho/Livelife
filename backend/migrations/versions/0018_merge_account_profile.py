"""Merge password-reset and profile-avatar schema histories."""

revision = "0018_merge_account_profile"
down_revision = ("0017_email_code_purpose", "0017_profile_avatar")
branch_labels = depends_on = None


def upgrade():
    pass


def downgrade():
    pass

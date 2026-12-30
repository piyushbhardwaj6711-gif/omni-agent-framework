"""Expiring, tenant and principal bound signup state."""
import sqlalchemy as sa
from alembic import op

revision = "846e1029ee41"
down_revision = "721aa87d51b1"
branch_labels = depends_on = None


def upgrade():
    if sa.inspect(op.get_bind()).has_table("whatsapp_signup_states"):
        return
    op.create_table("whatsapp_signup_states",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("workspace_id", sa.String(64), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("user_id", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False, index=True))


def downgrade():
    op.drop_table("whatsapp_signup_states")

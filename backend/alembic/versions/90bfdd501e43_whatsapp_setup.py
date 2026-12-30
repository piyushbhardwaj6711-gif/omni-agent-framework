"""Durable WhatsApp setup attempts."""
import sqlalchemy as sa
from alembic import op

revision = "90bfdd501e43"
down_revision = "846e1029ee41"
branch_labels = depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("whatsapp_setup"):
        op.create_table("whatsapp_setup",
            sa.Column("workspace_id", sa.String(64), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("state", sa.String(24), nullable=False),
            sa.Column("attempt_id", sa.String(64)),
            sa.Column("expires_at", sa.DateTime()))


def downgrade():
    op.drop_table("whatsapp_setup")

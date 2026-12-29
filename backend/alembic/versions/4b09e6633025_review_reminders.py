"""Campaign opt-in and one reviewable reminder for each accepted message."""
from alembic import op
import sqlalchemy as sa

revision = "4b09e6633025"
down_revision = "3aecfc230425"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if not any(c["name"] == "reminder_hours" for c in inspector.get_columns("wa_batches")):
        op.add_column("wa_batches", sa.Column("reminder_hours", sa.Integer(), nullable=True))
    if not inspector.has_table("wa_campaign_reminders"):
        op.create_table("wa_campaign_reminders",
            sa.Column("batch_id", sa.String(64), sa.ForeignKey("wa_batches.id", ondelete="CASCADE"), primary_key=True),
            sa.Column("row_number", sa.Integer(), primary_key=True, autoincrement=False),
            sa.Column("workspace_id", sa.String(64), nullable=False),
            sa.Column("customer_id", sa.String(64), nullable=False),
            sa.Column("message_id", sa.String(128), nullable=False, unique=True),
            sa.Column("due_at", sa.DateTime(), nullable=False),
            sa.Column("state", sa.String(24), nullable=False),
            sa.Column("review_id", sa.String(64), index=True))
        op.create_index("ix_campaign_reminder_due", "wa_campaign_reminders", ["state", "due_at"])
        op.create_index("ix_campaign_reminder_contact", "wa_campaign_reminders", ["workspace_id", "customer_id", "state"])


def downgrade():
    op.drop_table("wa_campaign_reminders")
    with op.batch_alter_table("wa_batches") as batch:
        batch.drop_column("reminder_hours")

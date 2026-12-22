"""Link imported contacts and store personal WhatsApp approval decisions."""
import sqlalchemy as sa
from alembic import op

revision = "f6a7b8c9d0e1"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade():
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    col = sa.Column
    if "wa_imported_contacts" not in tables:
        op.create_table("wa_imported_contacts",
            col("batch_id", sa.String(64), sa.ForeignKey("wa_batches.id", ondelete="CASCADE"), primary_key=True),
            col("row_number", sa.Integer, primary_key=True, autoincrement=False),
            col("customer_id", sa.String(64), sa.ForeignKey("whatsapp_customers.id"), nullable=False),
            col("created", sa.Boolean, nullable=False), col("reply_id", sa.String(128)))
        op.create_index("ix_import_customer", "wa_imported_contacts", ["customer_id", "batch_id"])
    if "wa_contact_stops" not in tables:
        op.create_table("wa_contact_stops",
            col("workspace_id", sa.String(64), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True),
            col("phone", sa.String(16), primary_key=True), col("message_id", sa.String(128), nullable=False),
            col("created_at", sa.DateTime, nullable=False))
    if "wa_followup_reviews" not in tables:
        op.create_table("wa_followup_reviews",
            col("id", sa.String(64), primary_key=True),
            col("workspace_id", sa.String(64), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
            col("customer_id", sa.String(64), nullable=False), col("conversation_id", sa.String(64), nullable=False),
            col("connection_id", sa.String(64), nullable=False), col("sender", sa.String(120), nullable=False),
            col("phone", sa.String(16), nullable=False), col("source_key", sa.String(200), nullable=False),
            col("source_message_id", sa.String(128)), col("task_id", sa.String(64)), col("deal_id", sa.String(64)),
            col("batch_id", sa.String(64)), col("row_number", sa.Integer), col("body", sa.UnicodeText, nullable=False),
            col("state", sa.String(20), nullable=False), col("reason", sa.Unicode(300)), col("reviewer_id", sa.String(64)),
            col("message_id", sa.String(128)), col("created_at", sa.DateTime, nullable=False), col("decided_at", sa.DateTime))
        op.create_index("ix_review_source", "wa_followup_reviews", ["workspace_id", "source_key"], unique=True)
        op.create_index("ix_review_contact", "wa_followup_reviews", ["workspace_id", "customer_id", "state"])


def downgrade():
    for name in ("wa_followup_reviews", "wa_contact_stops", "wa_imported_contacts"):
        op.drop_table(name)

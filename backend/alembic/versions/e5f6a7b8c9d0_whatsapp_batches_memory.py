"""Add WhatsApp spreadsheet delivery and contact memory.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
"""
from alembic import op
import sqlalchemy as sa

revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade():
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    col = sa.Column
    if "wa_batches" not in tables:
        op.create_table("wa_batches",
            col("id", sa.String(64), primary_key=True),
            col("workspace_id", sa.String(64), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
            col("filename", sa.Unicode(180), nullable=False), col("headers", sa.JSON, nullable=False),
            col("phone_column", sa.Unicode(100), nullable=False), col("local_india", sa.Boolean, nullable=False),
            col("state", sa.String(20), nullable=False), col("sender", sa.String(120)),
            col("template", sa.String(128)), col("language", sa.String(16)), col("pattern", sa.UnicodeText),
            col("reason", sa.Unicode(300)), col("created_at", sa.DateTime, nullable=False), col("started_at", sa.DateTime))
        op.create_index("ix_batch_workspace_time", "wa_batches", ["workspace_id", "created_at"])
    if "wa_batch_recipients" not in tables:
        op.create_table("wa_batch_recipients",
            col("batch_id", sa.String(64), sa.ForeignKey("wa_batches.id", ondelete="CASCADE"), primary_key=True),
            col("row_number", sa.Integer, primary_key=True, autoincrement=False),
            col("fields", sa.JSON, nullable=False), col("phone", sa.String(16)), col("state", sa.String(16), nullable=False),
            col("error", sa.Unicode(300)), col("message_id", sa.String(128)), col("claimed_at", sa.DateTime),
            col("updated_at", sa.DateTime, nullable=False))
        op.create_index("ix_recipient_queue", "wa_batch_recipients", ["batch_id", "state", "row_number"])
        op.create_index("ix_recipient_message", "wa_batch_recipients", ["message_id"])
    if "wa_send_slots" not in tables:
        op.create_table("wa_send_slots",
            col("workspace_id", sa.String(64), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True),
            col("available_at", sa.DateTime, nullable=False), col("owner", sa.String(64)))
    if "wa_memory_blocks" not in tables:
        op.create_table("wa_memory_blocks",
            col("workspace_id", sa.String(64), primary_key=True),
            col("customer_id", sa.String(64), sa.ForeignKey("whatsapp_customers.id", ondelete="CASCADE"), primary_key=True),
            col("until_id", sa.String(128), primary_key=True), col("until_at", sa.DateTime, nullable=False),
            col("summary", sa.UnicodeText, nullable=False), col("facts", sa.JSON, nullable=False))
        op.create_index("ix_wa_memory_contact", "wa_memory_blocks", ["workspace_id", "customer_id", "until_at"])
    if "wa_early_receipts" not in tables:
        op.create_table("wa_early_receipts",
            col("workspace_id", sa.String(64), primary_key=True), col("connection_id", sa.String(64), primary_key=True),
            col("message_id", sa.String(128), primary_key=True), col("state", sa.String(16), primary_key=True),
            col("error", sa.Unicode(255)), col("code", sa.String(32)), col("created_at", sa.DateTime, nullable=False))


def downgrade():
    for table in ("wa_early_receipts", "wa_memory_blocks", "wa_send_slots", "wa_batch_recipients", "wa_batches"):
        op.drop_table(table)

"""Pin scheduled occurrences to the original WhatsApp transport and sender."""
import sqlalchemy as sa
from alembic import op

revision = "07b8c9d0e1f2"
down_revision = "f6a7b8c9d0e1"
branch_labels = None
depends_on = None


def upgrade():
    # A historical schedule cannot safely inherit the current connection.
    table = "whatsapp_scheduled_tasks"
    if "sender_key" not in {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}:
        op.add_column(table, sa.Column("sender_key", sa.String(120), nullable=True))


def downgrade():
    op.drop_column("whatsapp_scheduled_tasks", "sender_key")

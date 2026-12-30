"""Campaign goals and silent operator questions."""
from alembic import op
import sqlalchemy as sa

revision = "3aecfc230425"
down_revision = "29daeb120314"
branch_labels = None
depends_on = None

fields = (("wa_batches", "goal", sa.Unicode(500)),
          ("whatsapp_conversations", "operator_message_id", sa.String(128)))


def upgrade():
    for table, column, kind in fields:
        if column not in {col["name"] for col in sa.inspect(op.get_bind()).get_columns(table)}:
            op.add_column(table, sa.Column(column, kind, nullable=True))


def downgrade():
    for table, column, _ in reversed(fields):
        with op.batch_alter_table(table) as batch:
            batch.drop_column(column)

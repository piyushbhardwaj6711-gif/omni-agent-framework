"""Independent tenant and delivery holds."""
import sqlalchemy as sa
from alembic import op

revision = "721aa87d51b1"
down_revision = "6da1ec72193a"
branch_labels = depends_on = None


def upgrade():
    for table, column in (
        ("workspaces", sa.Column("tenant_restricted", sa.Boolean(), nullable=False, server_default=sa.false())),
        ("whatsapp_customers", sa.Column("unknown_delivery_id", sa.String(128))),
    ):
        if column.name not in {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}:
            op.add_column(table, column)


def downgrade():
    op.drop_column("whatsapp_customers", "unknown_delivery_id")
    op.drop_column("workspaces", "tenant_restricted")

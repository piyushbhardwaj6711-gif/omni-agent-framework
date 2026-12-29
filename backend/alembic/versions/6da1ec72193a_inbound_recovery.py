"""Durable WhatsApp processing claims and dispatch boundary."""
import sqlalchemy as sa
from alembic import op

revision = "6da1ec72193a"
down_revision = "5c90db610829"
branch_labels = depends_on = None


def upgrade():
    # The previous revision also creates newly registered model columns on clean installs.
    columns = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("inbound_turns")}
    for name, kind in (("lease_token", sa.String(32)), ("lease_until", sa.DateTime()),
                       ("dispatch_state", sa.String(20))):
        if name not in columns:
            op.add_column("inbound_turns", sa.Column(name, kind, nullable=True))
    op.create_index("ix_inbound_recovery", "inbound_turns", ["pending", "lease_until", "created_at"])


def downgrade():
    op.drop_index("ix_inbound_recovery", table_name="inbound_turns")
    for name in ("dispatch_state", "lease_until", "lease_token"):
        op.drop_column("inbound_turns", name)

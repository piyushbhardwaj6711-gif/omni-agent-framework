"""Optional search data for reviewed answers. Preserve approvals on rollback."""
from alembic import op
import sqlalchemy as sa

revision = "29daeb120314"
down_revision = "18c9da01f203"
branch_labels = None
depends_on = None


def upgrade():
    if "retrieval" not in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("business_answers")}:
        op.add_column("business_answers", sa.Column("retrieval", sa.JSON(), nullable=True))


def downgrade():
    with op.batch_alter_table("business_answers") as table:
        table.drop_column("retrieval")

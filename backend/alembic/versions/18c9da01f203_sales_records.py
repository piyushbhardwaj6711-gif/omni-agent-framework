"""Persist workspace leads and reviewed business answers."""
from alembic import op
import sqlalchemy as sa

revision = "18c9da01f203"
down_revision = "07b8c9d0e1f2"
branch_labels = None
depends_on = None


def upgrade():
    names = sa.inspect(op.get_bind()).get_table_names()
    if "sales_leads" not in names:
        op.create_table("sales_leads",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("workspace_id", sa.String(64), sa.ForeignKey("workspaces.id"), nullable=False),
            sa.Column("details", sa.JSON(), nullable=False))
        op.create_index("ix_sales_leads_workspace_id", "sales_leads", ["workspace_id"])
    if "business_answers" not in names:
        op.create_table("business_answers",
            sa.Column("workspace_id", sa.String(64), sa.ForeignKey("workspaces.id"), primary_key=True),
            sa.Column("question", sa.Unicode(240), primary_key=True),
            sa.Column("answer", sa.UnicodeText(), nullable=False),
            sa.Column("source", sa.Unicode(240), nullable=False),
            sa.Column("approved_by", sa.String(64), nullable=False),
            sa.Column("approved_at", sa.DateTime(), nullable=False),
            sa.Column("expires_at", sa.DateTime(), nullable=False))


def downgrade():
    op.drop_table("business_answers")
    op.drop_table("sales_leads")

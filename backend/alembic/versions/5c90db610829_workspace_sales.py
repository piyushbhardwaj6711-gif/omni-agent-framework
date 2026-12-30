"""Verified sources, lead outcomes, turn telemetry and scoped incoming IDs."""
from alembic import op
import sqlalchemy as sa
from datetime import datetime, timezone
from db.models import (Workspace, WhatsAppCustomer, SalesLead, KnowledgeDoc, KnowledgeChunk,
                       WorkspaceProperty, LeadOutcome, TurnLog, InboundTurn)

revision = "5c90db610829"
down_revision = "4b09e6633025"
branch_labels = depends_on = None
tables = [KnowledgeDoc, KnowledgeChunk, WorkspaceProperty, LeadOutcome, TurnLog, InboundTurn]
changes = [(Workspace, ["broker_alert_email","broker_alert_phone","bridge_down_since","bridge_alert_at"]),
           (WhatsAppCustomer, ["first_inbound_at","notice_at"]),
           (SalesLead, ["score","temperature","created_at","phone"])]


def upgrade():
    bind = op.get_bind()
    if sa.inspect(bind).has_table("sales_leads"):
        op.rename_table("sales_leads","leads")
    for model, names in changes:
        table = model.__table__
        existing = {c["name"] for c in sa.inspect(bind).get_columns(table.name)}
        for name in names:
            if name not in existing:
                col = table.c[name]
                op.add_column(table.name, sa.Column(name, col.type, nullable=col.nullable,
                              server_default=col.server_default))
    leads = SalesLead.__table__
    for row in bind.execute(sa.select(leads.c.id, leads.c.details)).mappings():
        data = row["details"]
        created = datetime.fromisoformat(data["created_at"]) if data.get("created_at") else None
        if created and created.tzinfo:
            created = created.astimezone(timezone.utc).replace(tzinfo=None)
        bind.execute(leads.update().where(leads.c.id == row["id"]).values(
            score=data.get("score",0),temperature=str(data.get("temperature","COLD")).upper(),
            phone=(data.get("phone") or "")[:32],created_at=created))
    for ix in leads.indexes:
        if ix.name in {"ix_lead_tier","ix_lead_phone"}:
            ix.create(bind,checkfirst=True)
    for model in tables:
        model.__table__.create(bind,checkfirst=True)


def downgrade():
    for model in reversed(tables):
        model.__table__.drop(op.get_bind(), checkfirst=True)
    for name in ("ix_lead_phone","ix_lead_tier"):
        op.drop_index(name,table_name="leads")
    for model,names in reversed(changes):
        for name in names:
            op.drop_column(model.__tablename__, name)
    op.rename_table("leads","sales_leads")

"""Durable WhatsApp batch queue and incremental contact memory."""
from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, Unicode, UnicodeText
from sqlalchemy.orm import Mapped, mapped_column

from db.base import Base, utcnow


class Batch(Base):
    __tablename__ = "wa_batches"
    __table_args__ = (Index("ix_batch_workspace_time", "workspace_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    filename: Mapped[str] = mapped_column(Unicode(180))
    goal: Mapped[Optional[str]] = mapped_column(Unicode(500))
    reminder_hours: Mapped[Optional[int]] = mapped_column()
    headers: Mapped[list] = mapped_column(JSON)
    phone_column: Mapped[str] = mapped_column(Unicode(100))
    local_india: Mapped[bool] = mapped_column(default=False)
    state: Mapped[str] = mapped_column(String(20), default="preview")
    sender: Mapped[Optional[str]] = mapped_column(String(120))
    template: Mapped[Optional[str]] = mapped_column(String(128))
    language: Mapped[Optional[str]] = mapped_column(String(16))
    pattern: Mapped[Optional[str]] = mapped_column(UnicodeText)
    reason: Mapped[Optional[str]] = mapped_column(Unicode(300))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime)


class Recipient(Base):
    __tablename__ = "wa_batch_recipients"
    __table_args__ = (
        Index("ix_recipient_queue", "batch_id", "state", "row_number"),
        Index("ix_recipient_message", "message_id"),
    )

    batch_id: Mapped[str] = mapped_column(ForeignKey("wa_batches.id", ondelete="CASCADE"), primary_key=True)
    row_number: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    fields: Mapped[dict] = mapped_column(JSON)
    phone: Mapped[Optional[str]] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16))
    error: Mapped[Optional[str]] = mapped_column(Unicode(300))
    message_id: Mapped[Optional[str]] = mapped_column(String(128))
    claimed_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class SendSlot(Base):
    """One atomic throttle/lease per workspace across API workers and batches."""
    __tablename__ = "wa_send_slots"
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True)
    available_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    owner: Mapped[Optional[str]] = mapped_column(String(64))


class MemoryBlock(Base):
    __tablename__ = "wa_memory_blocks"
    __table_args__ = (Index("ix_wa_memory_contact", "workspace_id", "customer_id", "until_at"),)

    workspace_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("whatsapp_customers.id", ondelete="CASCADE"), primary_key=True)
    until_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    until_at: Mapped[datetime] = mapped_column(DateTime)
    summary: Mapped[str] = mapped_column(UnicodeText)
    facts: Mapped[dict] = mapped_column(JSON)


class Receipt(Base):
    """Short-lived buffer when a provider callback races the outbound commit."""
    __tablename__ = "wa_early_receipts"
    workspace_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    connection_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    message_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    state: Mapped[str] = mapped_column(String(16), primary_key=True)
    error: Mapped[Optional[str]] = mapped_column(Unicode(255))
    code: Mapped[Optional[str]] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ImportedContact(Base):
    """One canonical customer per accepted sheet row. Preview does not change contacts."""
    __tablename__ = "wa_imported_contacts"
    __table_args__ = (Index("ix_import_customer", "customer_id", "batch_id"),)
    batch_id: Mapped[str] = mapped_column(ForeignKey("wa_batches.id", ondelete="CASCADE"), primary_key=True)
    row_number: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    customer_id: Mapped[str] = mapped_column(ForeignKey("whatsapp_customers.id"))
    created: Mapped[bool] = mapped_column()
    reply_id: Mapped[Optional[str]] = mapped_column(String(128))


class ContactStop(Base):
    """Sticky suppression independent of mutable summaries, reports and imports."""
    __tablename__ = "wa_contact_stops"
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True)
    phone: Mapped[str] = mapped_column(String(16), primary_key=True)
    message_id: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class FollowUp(Base):
    __tablename__ = "wa_followup_reviews"
    __table_args__ = (
        Index("ix_review_source", "workspace_id", "source_key", unique=True),
        Index("ix_review_contact", "workspace_id", "customer_id", "state"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    customer_id: Mapped[str] = mapped_column(String(64))
    conversation_id: Mapped[str] = mapped_column(String(64))
    connection_id: Mapped[str] = mapped_column(String(64))
    sender: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(16))
    source_key: Mapped[str] = mapped_column(String(200))
    source_message_id: Mapped[Optional[str]] = mapped_column(String(128))
    task_id: Mapped[Optional[str]] = mapped_column(String(64))
    deal_id: Mapped[Optional[str]] = mapped_column(String(64))
    batch_id: Mapped[Optional[str]] = mapped_column(String(64))
    row_number: Mapped[Optional[int]] = mapped_column()
    body: Mapped[str] = mapped_column(UnicodeText)
    state: Mapped[str] = mapped_column(String(20), default="pending")
    reason: Mapped[Optional[str]] = mapped_column(Unicode(300))
    reviewer_id: Mapped[Optional[str]] = mapped_column(String(64))
    message_id: Mapped[Optional[str]] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    decided_at: Mapped[Optional[datetime]] = mapped_column(DateTime)


class CampaignReminder(Base):
    """One opt-in review opportunity per accepted opening, never a send job."""
    __tablename__ = "wa_campaign_reminders"
    __table_args__ = (Index("ix_campaign_reminder_due", "state", "due_at"),
                      Index("ix_campaign_reminder_contact", "workspace_id", "customer_id", "state"))
    batch_id: Mapped[str] = mapped_column(ForeignKey("wa_batches.id", ondelete="CASCADE"), primary_key=True)
    row_number: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    workspace_id: Mapped[str] = mapped_column(String(64))
    customer_id: Mapped[str] = mapped_column(String(64))
    message_id: Mapped[str] = mapped_column(String(128), unique=True)
    due_at: Mapped[datetime] = mapped_column(DateTime)
    state: Mapped[str] = mapped_column(String(24), default="scheduled")
    review_id: Mapped[Optional[str]] = mapped_column(String(64), index=True)

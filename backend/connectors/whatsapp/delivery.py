"""Workspace-scoped, monotonic delivery state for inbox and spreadsheet messages."""
import logging
from datetime import timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from db.base import utcnow
from db.models import WhatsAppMessage as Message
from db.whatsapp import Batch, ImportedContact, Receipt, Recipient

logger = logging.getLogger(__name__)
MAX_EARLY_RECEIPTS = 2000
VALID_RECEIPT_STATES = ("sent", "delivered", "read", "failed")
PREVIOUS = {
    "sent": (),
    "failed": ("sent",),
    "delivered": ("sent", "failed"),
    "read": ("sent", "failed", "delivered"),
    "replied": ("sent", "failed", "delivered", "read"),
}


def _apply(db, workspace, connection, mid, state, code, reason):
    scope = (Message.workspace_id == workspace, Message.connection_id == connection,
             Message.id == mid, Message.direction == "outbound")
    if not db.scalar(select(Message.id).where(*scope)):
        return False
    if state == "failed":
        reason = (reason or "WhatsApp reported a delivery failure. Check the number and template.")[:255]
        logger.warning("WhatsApp receipt failed workspace=%s message=%s code=%s", workspace, mid, code)
    else:
        reason = code = None
    db.execute(update(Message).where(*scope, Message.status.in_(PREVIOUS[state])).values(
        status=state, error_code=code, error_message=reason))
    db.execute(update(Recipient).where(
        Recipient.batch_id.in_(select(Batch.id).where(Batch.workspace_id == workspace)),
        Recipient.message_id == mid, Recipient.state.in_(PREVIOUS[state])
    ).values(state=state, error=reason).execution_options(synchronize_session=False))
    return True


def _prune_early_receipts(db) -> None:
    db.execute(delete(Receipt).where(Receipt.created_at < utcnow() - timedelta(days=1)))
    total = int(db.scalar(select(func.count()).select_from(Receipt)) or 0)
    if total >= MAX_EARLY_RECEIPTS:
        overflow = total - MAX_EARLY_RECEIPTS + 1
        stale_keys = list(
            db.execute(
                select(
                    Receipt.workspace_id,
                    Receipt.connection_id,
                    Receipt.message_id,
                    Receipt.state,
                )
                .order_by(Receipt.created_at.asc())
                .limit(overflow)
            ).all()
        )
        for ws_id, conn_id, m_id, st in stale_keys:
            db.execute(
                delete(Receipt).where(
                    Receipt.workspace_id == ws_id,
                    Receipt.connection_id == conn_id,
                    Receipt.message_id == m_id,
                    Receipt.state == st,
                )
            )


def receive(db, conn, mid, state, code=None, reason=None):
    if state not in VALID_RECEIPT_STATES or not isinstance(mid, str) or not mid or len(mid) > 128:
        return
    if state == "sent":
        return
    code = str(code)[:32] if code else None
    reason = str(reason)[:255] if reason else None
    if not _apply(db, conn.workspace_id, conn.id, mid, state, code, reason):
        _prune_early_receipts(db)
        db.add(Receipt(workspace_id=conn.workspace_id, connection_id=conn.id, message_id=mid,
                       state=state, code=code, error=reason))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()  # Duplicate early callback.
    db.expire_all()


def reconcile(db):
    db.execute(delete(Receipt).where(Receipt.created_at < utcnow() - timedelta(days=1)))
    rows = db.scalars(select(Receipt).join(Message, (Message.id == Receipt.message_id) &
                      (Message.workspace_id == Receipt.workspace_id) &
                      (Message.connection_id == Receipt.connection_id)).limit(100)).all()
    for row in rows:
        _apply(db, row.workspace_id, row.connection_id, row.message_id, row.state, row.code, row.error)
        db.delete(row)
    db.commit()


def record_reply(db, conn, conversation, quoted_id=None, received_at=None, inbound_id=None):
    """Credit a quoted send, otherwise only the latest outbound in this thread."""
    query = select(Message.id).where(Message.workspace_id == conn.workspace_id, Message.connection_id == conn.id,
                                  Message.conversation_id == conversation.id, Message.direction == "outbound",
                                  Message.status != "failed")
    if received_at:
        query = query.where(Message.created_at < received_at + timedelta(seconds=1))
    # Distinguish contact response from a receipt on a particular provider ID.
    # A later follow-up can be the quoted message while the original row is still unanswered.
    if inbound_id:
        answered_ids = list(db.scalars(select(Recipient.message_id).where(
            Recipient.message_id.in_(query),
            Recipient.state.in_(("sent", "read", "delivered")),
            Recipient.batch_id.in_(select(Batch.id).where(Batch.workspace_id == conn.workspace_id)),
        )))
        answered = select(Recipient.batch_id).where(Recipient.message_id.in_(query),
            Recipient.state.in_(("sent", "read", "delivered")))
        db.execute(update(ImportedContact).where(ImportedContact.customer_id == conversation.customer_id,
            ImportedContact.batch_id.in_(answered), ImportedContact.reply_id.is_(None))
            .values(reply_id=inbound_id).execution_options(synchronize_session=False))
        db.execute(update(Recipient).where(Recipient.message_id.in_(query),
            Recipient.state.in_(("sent", "read", "delivered")),
            Recipient.batch_id.in_(select(Batch.id).where(Batch.workspace_id == conn.workspace_id)))
            .values(state="replied", error=None).execution_options(synchronize_session=False))
        for batch_mid in dict.fromkeys(answered_ids):
            if batch_mid:
                _apply(db, conn.workspace_id, conn.id, batch_mid, "replied", None, None)
    if quoted_id:
        query = query.where(Message.id == quoted_id)
    mid = db.scalar(query.order_by(Message.created_at.desc(), Message.id.desc()).limit(1))
    # Manual and reviewed follow-ups may have no spreadsheet row.
    if mid:
        _apply(db, conn.workspace_id, conn.id, mid, "replied", None, None)

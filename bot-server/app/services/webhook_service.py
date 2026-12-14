"""Deduplicate authenticated webhooks and track the Messenger reply window."""
from datetime import datetime, timedelta
from hashlib import sha256

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import WebhookReceipt, utcnow


def _digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def claim_event(
    db: Session, platform: str, scope: str, event_id: str, address: str,
    sent_at: datetime | None = None,
) -> bool:
    now = utcnow()
    receipt = WebhookReceipt(event_hash=_digest(f"{platform}:{scope}:{event_id}"))
    if platform == "messenger":
        # Use the signed event time. A delayed webhook must never extend the window.
        if not sent_at or sent_at <= now - timedelta(hours=24):
            return False
        receipt.messenger_sender_hash = _digest(address)
        receipt.messenger_until = min(sent_at, now) + timedelta(hours=24)
    db.execute(delete(WebhookReceipt).where(WebhookReceipt.received_at < now - timedelta(days=2)))
    db.add(receipt)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return False
    return True


def messenger_can_reply(db: Session, address: str) -> bool:
    return db.scalar(select(WebhookReceipt.event_hash).where(
        WebhookReceipt.messenger_sender_hash == _digest(address),
        WebhookReceipt.messenger_until > utcnow(),
    ).limit(1)) is not None

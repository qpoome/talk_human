"""Daily contributions are private and separate from message delivery."""
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import case, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from ..core.i18n import tr
from ..models import DailyPeace

TAIPEI = timezone(timedelta(hours=8))
logger = logging.getLogger(__name__)


def today() -> str:
    return datetime.now(TAIPEI).date().isoformat()


def summary(db: Session, user_id: str, simulated: bool) -> str:
    value = db.scalar(select(DailyPeace.count).where(
        DailyPeace.user_id == user_id, DailyPeace.simulated == simulated, DailyPeace.day == today()
    ))
    return tr("peace.today", value or 0)


def record_save(db: Session, user_id: str, simulated: bool) -> str:
    """Called only after successful delivery. A failed tally must never invite a resend."""
    day = today()
    mine = (DailyPeace.user_id == user_id, DailyPeace.simulated == simulated)
    increment = update(DailyPeace).where(*mine, DailyPeace.day <= day).values(
        count=case((DailyPeace.day == day, DailyPeace.count + 1), else_=1), day=day,
    )
    try:
        if not db.execute(increment).rowcount:
            db.add(DailyPeace(user_id=user_id, simulated=simulated, day=day, count=1))
            try:
                db.flush()
            except IntegrityError:
                # Another confirmation may have initialized the same account's tally.
                db.rollback()
                if not db.execute(increment).rowcount:
                    raise
        db.commit()
        return "\n🏆 " + tr("ui.peaceEarned")
    except SQLAlchemyError:
        db.rollback()
        logger.warning("Could not update daily peace count after delivery")
        return ""

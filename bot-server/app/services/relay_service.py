from __future__ import annotations

import json
import secrets
from collections.abc import Awaitable, Callable
from datetime import timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.i18n import tr
from ..core.engine import HybridEngine
from ..core.security import decrypt_secret, encrypt_secret, generate_short_code
from ..models import PlatformIdentity, RelaySeat, User, utcnow
from . import peace_service
from .webhook_service import messenger_can_reply

Delivery = Callable[[str, str, str], Awaitable[bool]]
EMPTY = dict(preview=None, confirm_code=None, confirm_until=None)


def _pair_help() -> str:
    return tr("relay.help")


def leave(db: Session, user_id: str) -> None:
    seat = db.get(RelaySeat, user_id)
    if seat:
        db.execute(delete(RelaySeat).where(RelaySeat.room == seat.room))


def _bound(db: Session, seat: RelaySeat) -> bool:
    return db.scalar(select(PlatformIdentity.id).where(
        PlatformIdentity.user_id == seat.user_id,
        PlatformIdentity.platform == seat.platform,
        PlatformIdentity.platform_user_id == seat.address,
    )) is not None


def _pair(db: Session, user: User, platform: str, address: str, simulated: bool, rest: str) -> str:
    args = rest.split()
    seat = RelaySeat(user_id=user.id, platform=platform, address=address, simulated=simulated)
    if args == ["invite"]:
        seat.room = secrets.token_hex(16)
        seat.invite = generate_short_code(10)
        seat.invite_until = utcnow() + timedelta(minutes=10)
        db.add(seat)
        db.commit()
        return tr("relay.invite", seat.invite)
    if len(args) != 2 or args[0] != "join":
        return _pair_help()
    code = args[1].upper()
    inviter = db.scalar(select(RelaySeat).where(
        RelaySeat.invite == code, RelaySeat.invite_until > utcnow(),
        RelaySeat.simulated == simulated, RelaySeat.user_id != user.id,
    ))
    if not inviter or not _bound(db, inviter):
        return tr("relay.invalid")
    # Claim once, including when two people try the same code concurrently.
    claim = db.execute(update(RelaySeat).where(
        RelaySeat.room == inviter.room, RelaySeat.invite == code,
        RelaySeat.invite_until > utcnow(),
    ).values(invite=None, invite_until=None).execution_options(synchronize_session=False))
    if claim.rowcount != 1:
        db.rollback()
        return tr("relay.expired")
    seat.room = inviter.room
    db.add(seat)
    name = db.get(User, inviter.user_id).username
    db.commit()
    return tr("relay.paired", name)


async def handle_relay(
    db: Session, engine: HybridEngine, user: User, platform: str, address: str,
    cmd: str, rest: str, deliver: Delivery | None,
) -> str:
    if cmd == "/today":
        return peace_service.summary(db, user.id, deliver is None)
    now = utcnow()
    db.execute(delete(RelaySeat).where(RelaySeat.invite_until <= now))
    db.execute(update(RelaySeat).where(RelaySeat.confirm_until <= now).values(**EMPTY))
    db.commit()
    seat = db.get(RelaySeat, user.id)
    simulated = deliver is None
    if not seat:
        if cmd != "/pair" or platform not in {"line", "slack", "telegram", "messenger"}:
            return _pair_help()
        try:
            return _pair(db, user, platform, address, simulated, rest)
        except IntegrityError:
            db.rollback()
            return tr("relay.changed")
    if seat.simulated != simulated:
        return tr("relay.separate")
    if cmd == "/unpair":
        leave(db, user.id)
        db.commit()
        return tr("relay.unpaired")
    if (seat.platform, seat.address) != (platform, address):
        return tr("relay.original")
    if seat.invite:
        return tr("relay.waiting", seat.invite)
    room = seat.room
    peer = db.scalar(select(RelaySeat).where(
        RelaySeat.room == room, RelaySeat.user_id != user.id, RelaySeat.simulated == simulated,
    ))
    if not peer or not _bound(db, peer):
        leave(db, user.id)
        db.commit()
        return tr("relay.ended")
    recipient = db.get(User, peer.user_id).username
    mine = (RelaySeat.user_id == user.id, RelaySeat.room == room)
    if cmd == "/pair":
        return tr("relay.status", recipient)
    if cmd == "/cancel":
        db.execute(update(RelaySeat).where(*mine).values(**EMPTY))
        db.commit()
        return tr("relay.cancelled")
    if cmd == "/send":
        if not rest or not seat.preview or rest.upper() != seat.confirm_code:
            return tr("relay.code")
        if not simulated and peer.platform == "messenger" and not messenger_can_reply(db, peer.address):
            return tr("relay.messengerExpired")
        # Consume before any network I/O. Never blindly retry a possibly successful delivery.
        preview = seat.preview
        result = db.execute(update(RelaySeat).where(
            *mine, RelaySeat.confirm_code == rest.upper(), RelaySeat.confirm_until > utcnow(),
        ).values(**EMPTY).execution_options(synchronize_session=False))
        db.commit()
        if result.rowcount != 1:
            return tr("relay.stale")
        value = decrypt_secret(preview, engine.settings.secret_key)
        if not value:
            return tr("relay.unreadable")
        draft = json.loads(value)
        text = draft["text"]
        if deliver is None:
            receipt = tr("relay.simulated", recipient, text)
        elif await deliver(peer.platform, peer.address, text):
            receipt = tr("relay.submitted", peer.platform.upper(), recipient)
        else:
            return tr("relay.unknown")
        if draft.get("cooled"):
            receipt += peace_service.record_save(db, user.id, simulated)
        return receipt

    if not rest:
        return tr("relay.usage")
    style, text = parse_style(rest, engine)
    # Reserve the slot before inference. A newer preview or /cancel invalidates this request.
    code = generate_short_code()
    db.execute(update(RelaySeat).where(*mine).values(
        preview=None, confirm_code=code, confirm_until=utcnow() + timedelta(minutes=5),
    ))
    db.commit()
    try:
        rewritten = await engine.rewrite(text, style)
    except Exception:
        return tr("relay.failed")
    rating, cooled = engine.skills.peace.compare(text, rewritten)
    encrypted = encrypt_secret(json.dumps({"text": rewritten, "cooled": cooled}), engine.settings.secret_key)
    result = db.execute(update(RelaySeat).where(
        *mine, RelaySeat.confirm_code == code, RelaySeat.confirm_until > utcnow(),
    ).values(
        preview=encrypted, confirm_until=utcnow() + timedelta(minutes=5),
    ))
    db.commit()
    if result.rowcount != 1:
        return tr("relay.discarded")
    warning = tr("relay.unchanged") if rewritten == text else ""
    return tr("relay.preview", recipient, warning, rewritten, code) + "\n" + rating


def parse_style(text: str, engine: HybridEngine) -> tuple[str, str]:
    if text.startswith("--"):
        pieces = text[2:].split(maxsplit=1)
        if len(pieces) == 2 and pieces[0] in engine.relay.styles:
            return pieces[0], pieces[1]
        return "", ""
    return "neutral", text

from __future__ import annotations

import json
import secrets
from collections.abc import Awaitable, Callable
from datetime import timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..core.engine import HybridEngine
from ..core.security import decrypt_secret, encrypt_secret, generate_short_code
from ..models import PlatformIdentity, RelaySeat, User, utcnow

Delivery = Callable[[str, str, str], Awaitable[bool]]
EMPTY = dict(preview=None, confirm_code=None, confirm_until=None)
PAIR_HELP = "私訊 /pair invite 取得邀請碼，另一人私訊 /pair join 邀請碼。用 /pair 查看狀態，/unpair 結束。"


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
        return f"🕊 請私下分享 /pair join {seat.invite}（10 分鐘內限一人）。可用 /unpair 撤銷。"
    if len(args) != 2 or args[0] != "join":
        return PAIR_HELP
    code = args[1].upper()
    inviter = db.scalar(select(RelaySeat).where(
        RelaySeat.invite == code, RelaySeat.invite_until > utcnow(),
        RelaySeat.simulated == simulated, RelaySeat.user_id != user.id,
    ))
    if not inviter or not _bound(db, inviter):
        return "邀請碼無效、已使用或已逾期。"
    # Claim once, including when two people try the same code concurrently.
    claim = db.execute(update(RelaySeat).where(
        RelaySeat.room == inviter.room, RelaySeat.invite == code,
        RelaySeat.invite_until > utcnow(),
    ).values(invite=None, invite_until=None).execution_options(synchronize_session=False))
    if claim.rowcount != 1:
        db.rollback()
        return "邀請碼已失效。"
    seat.room = inviter.room
    db.add(seat)
    name = db.get(User, inviter.user_id).username
    db.commit()
    return f"🕊 已與 @{name} 配對。私訊 /relay 你想說的話，確認前不會送出。"


async def handle_relay(
    db: Session, engine: HybridEngine, user: User, platform: str, address: str,
    cmd: str, rest: str, deliver: Delivery | None,
) -> str:
    now = utcnow()
    db.execute(delete(RelaySeat).where(RelaySeat.invite_until <= now))
    db.execute(update(RelaySeat).where(RelaySeat.confirm_until <= now).values(**EMPTY))
    db.commit()
    seat = db.get(RelaySeat, user.id)
    simulated = deliver is None
    if not seat:
        if cmd != "/pair" or platform not in {"line", "slack"}:
            return PAIR_HELP
        try:
            return _pair(db, user, platform, address, simulated, rest)
        except IntegrityError:
            db.rollback()
            return "配對狀態已改變，請輸入 /pair 確認。"
    if seat.simulated != simulated:
        return "測試與正式配對分開，請從原本的模式解除配對。"
    if cmd == "/unpair":
        leave(db, user.id)
        db.commit()
        return "已解除配對，邀請與雙方預覽均已失效。"
    if (seat.platform, seat.address) != (platform, address):
        return "請回到配對時的私訊操作，或用 /unpair 結束。"
    if seat.invite:
        return f"等待配對，請私下分享 /pair join {seat.invite}。用 /unpair 撤銷。"
    room = seat.room
    peer = db.scalar(select(RelaySeat).where(
        RelaySeat.room == room, RelaySeat.user_id != user.id, RelaySeat.simulated == simulated,
    ))
    if not peer or not _bound(db, peer):
        leave(db, user.id)
        db.commit()
        return "對方已解除綁定，配對已結束。"
    recipient = db.get(User, peer.user_id).username
    mine = (RelaySeat.user_id == user.id, RelaySeat.room == room)
    if cmd == "/pair":
        return f"目前與 @{recipient} 配對。/relay 內容 可預覽，/cancel 取消草稿，/unpair 結束。"
    if cmd == "/cancel":
        db.execute(update(RelaySeat).where(*mine).values(**EMPTY))
        db.commit()
        return "已取消待送訊息。"
    if cmd == "/send":
        if not rest or not seat.preview or rest.upper() != seat.confirm_code:
            return "確認碼失效，請重新 /relay 預覽。"
        # Consume before any network I/O. Never blindly retry a possibly successful delivery.
        preview = seat.preview
        result = db.execute(update(RelaySeat).where(
            *mine, RelaySeat.confirm_code == rest.upper(), RelaySeat.confirm_until > utcnow(),
        ).values(**EMPTY).execution_options(synchronize_session=False))
        db.commit()
        if result.rowcount != 1:
            return "預覽已失效。"
        value = decrypt_secret(preview, engine.settings.secret_key)
        if not value:
            return "預覽無法讀取，請重新 /relay。"
        text = json.loads(value)["text"]
        if deliver is None:
            return f"🧪 模擬 @{recipient} 收到（未對外傳送）\n{text}"
        if await deliver(peer.platform, peer.address, text):
            return f"🕊 已交給 {peer.platform.upper()} 傳送至 @{recipient}。"
        return "無法確認是否送達，請先與對方確認。沒有自動重送。"

    if not rest:
        return "用法：/relay [--風格] 內容，例如 /relay --polite 你到底想怎樣？"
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
        return "無法完成改寫，請檢查長度（1～1500 字）、風格及模型。沒有送出。"
    encrypted = encrypt_secret(json.dumps({"text": rewritten}), engine.settings.secret_key)
    result = db.execute(update(RelaySeat).where(
        *mine, RelaySeat.confirm_code == code, RelaySeat.confirm_until > utcnow(),
    ).values(
        preview=encrypted, confirm_until=utcnow() + timedelta(minutes=5),
    ))
    db.commit()
    if result.rowcount != 1:
        return "這份預覽已取消或過期，沒有送出。"
    warning = "（語氣未改變，請再確認）" if rewritten == text else ""
    return (f"預覽給 @{recipient} {warning}\n{rewritten}\n\n"
            f"核對後輸入 /send {code}（5 分鐘內有效），或 /cancel。")


def parse_style(text: str, engine: HybridEngine) -> tuple[str, str]:
    if text.startswith("--"):
        pieces = text[2:].split(maxsplit=1)
        if len(pieces) == 2 and pieces[0] in engine.relay.styles:
            return pieces[0], pieces[1]
        return "", ""
    return "neutral", text

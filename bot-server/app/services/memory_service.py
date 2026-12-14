from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..core.i18n import tr
from ..models import MessageTurn


@dataclass
class TargetSummary:
    target_name: str
    turn_count: int
    last_message_at: datetime


def get_window_turns(
    db: Session,
    group_id: str,
    target_name: str,
    window_size: int,
    user_id: str,
) -> list[MessageTurn]:
    """Fetch the most recent N turns for (user_id, group_id, target_name) in chronological order."""
    stmt = (
        select(MessageTurn)
        .where(
            MessageTurn.group_id == group_id,
            MessageTurn.user_id == user_id,
            MessageTurn.target_name == target_name,
        )
        .order_by(MessageTurn.id.desc())
        .limit(window_size)
    )
    recent_desc = list(db.scalars(stmt).all())
    recent_desc.reverse()
    return recent_desc


def format_context_prompt(
    turns: list[MessageTurn],
    group_name: str,
    target_name: str,
    latest_message: str,
    window_size: int,
) -> str:
    lines: list[str] = []
    for idx, turn in enumerate(turns, start=1):
        speaker_label = tr("chat.other", target_name) if turn.speaker == "other" else tr("chat.mine")
        lines.append(f"{idx}. [{speaker_label}] {turn.content}")

    history_block = "\n".join(lines) if lines else tr("memory.new")

    return "\n".join(
        [
            tr("memory.title"),
            tr("memory.group", group_name),
            tr("memory.target", target_name),
            "",
            tr("memory.recent", len(turns), window_size),
            history_block,
            "",
            tr("memory.latest", target_name),
            latest_message.strip(),
        ]
    )


def add_turn(
    db: Session,
    group_id: str,
    target_name: str,
    user_id: str,
    speaker: str,
    content: str,
    detected_mode: str | None = None,
    briefing_json: str | None = None,
) -> MessageTurn:
    turn = MessageTurn(
        group_id=group_id,
        target_name=target_name.strip(),
        user_id=user_id,
        speaker=speaker,
        content=content.strip(),
        detected_mode=detected_mode,
        briefing_json=briefing_json,
    )
    db.add(turn)
    db.commit()
    db.refresh(turn)
    return turn


def list_targets(db: Session, group_id: str, user_id: str) -> list[TargetSummary]:
    stmt = (
        select(
            MessageTurn.target_name,
            func.count(MessageTurn.id),
            func.max(MessageTurn.created_at),
        )
        .where(MessageTurn.group_id == group_id, MessageTurn.user_id == user_id)
        .group_by(MessageTurn.target_name)
        .order_by(func.max(MessageTurn.created_at).desc())
    )
    return [
        TargetSummary(target_name=name, turn_count=int(cnt), last_message_at=last_at)
        for name, cnt, last_at in db.execute(stmt).all()
    ]


def clear_target(db: Session, group_id: str, target_name: str, user_id: str) -> int:
    stmt = delete(MessageTurn).where(
        MessageTurn.group_id == group_id,
        MessageTurn.user_id == user_id,
        MessageTurn.target_name == target_name.strip(),
    )
    result = db.execute(stmt)
    db.commit()
    return int(result.rowcount or 0)

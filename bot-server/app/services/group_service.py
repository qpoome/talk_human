from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..core.security import generate_group_id
from ..models import Group, GroupMember, User
from ..schemas import AnalysisMode

VALID_MODES: set[str] = {"auto", "workplace", "dating"}


@dataclass
class GroupSummary:
    id: str
    name: str
    default_mode: str
    role: str
    member_count: int
    is_active: bool


def create_group(
    db: Session,
    user: User,
    name: str,
    default_mode: AnalysisMode = "auto",
) -> Group:
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("團體名稱不可為空，例如：/group create 公司群 workplace")
    if len(clean_name) > 80:
        raise ValueError("團體名稱過長（最多 80 字）。")
    mode = default_mode.strip().lower()
    if mode not in VALID_MODES:
        raise ValueError("預設模式只支援：auto、workplace、dating。")

    group_id = generate_group_id()
    while db.get(Group, group_id) is not None:
        group_id = generate_group_id()

    group = Group(
        id=group_id,
        name=clean_name,
        default_mode=mode,
        owner_user_id=user.id,
    )
    db.add(group)
    db.flush()

    member = GroupMember(group_id=group.id, user_id=user.id, role="owner")
    db.add(member)
    user.active_group_id = group.id
    db.commit()
    db.refresh(group)
    return group


def join_group(db: Session, user: User, group_id: str) -> tuple[Group, bool]:
    """Joins a group by its group_id. Returns (group, already_member)."""
    clean_id = group_id.strip()
    group = db.get(Group, clean_id)
    if not group:
        raise ValueError(f"找不到團體 ID `{clean_id}`，請確認是否輸入正確（例如 grp_1a2b3c4d）。")

    existing = db.scalar(
        select(GroupMember).where(
            GroupMember.group_id == group.id,
            GroupMember.user_id == user.id,
        )
    )
    already_member = existing is not None
    if not already_member:
        db.add(GroupMember(group_id=group.id, user_id=user.id, role="member"))

    user.active_group_id = group.id
    db.commit()
    db.refresh(group)
    return group, already_member


def get_active_group(db: Session, user: User) -> Group | None:
    if not user.active_group_id:
        return None
    is_member = db.scalar(
        select(GroupMember).where(
            GroupMember.group_id == user.active_group_id,
            GroupMember.user_id == user.id,
        )
    )
    if not is_member:
        return None
    return db.get(Group, user.active_group_id)


def switch_group(db: Session, user: User, group_ref: str) -> Group:
    """Switch active group by exact group_id or group name (among groups the user belongs to)."""
    ref = group_ref.strip()
    stmt = (
        select(Group)
        .join(GroupMember, GroupMember.group_id == Group.id)
        .where(GroupMember.user_id == user.id)
    )
    groups = list(db.scalars(stmt).all())

    # Match by ID first
    for g in groups:
        if g.id == ref:
            user.active_group_id = g.id
            db.commit()
            return g

    # Match by name
    name_matches = [g for g in groups if g.name == ref]
    if len(name_matches) == 1:
        user.active_group_id = name_matches[0].id
        db.commit()
        return name_matches[0]
    if len(name_matches) > 1:
        ids = "、".join(g.id for g in name_matches)
        raise ValueError(f"你有不只一個叫「{ref}」的團體，請改用團體 ID 切換：{ids}")

    raise ValueError(f"你尚未加入團體 `{ref}`。請先使用 /group list 查看清單，或 /group join <團體ID> 加入。")


def list_user_groups(db: Session, user: User) -> list[GroupSummary]:
    stmt = (
        select(Group, GroupMember.role)
        .join(GroupMember, GroupMember.group_id == Group.id)
        .where(GroupMember.user_id == user.id)
        .order_by(Group.created_at.asc())
    )
    rows = db.execute(stmt).all()
    if not rows:
        return []

    group_ids = [g.id for g, _ in rows]
    counts_stmt = (
        select(GroupMember.group_id, func.count(GroupMember.id))
        .where(GroupMember.group_id.in_(group_ids))
        .group_by(GroupMember.group_id)
    )
    count_map = {gid: cnt for gid, cnt in db.execute(counts_stmt).all()}

    return [
        GroupSummary(
            id=g.id,
            name=g.name,
            default_mode=g.default_mode,
            role=role,
            member_count=int(count_map.get(g.id, 1)),
            is_active=(user.active_group_id == g.id),
        )
        for g, role in rows
    ]


def update_group_mode(db: Session, group: Group, mode: str) -> Group:
    clean = mode.strip().lower()
    if clean not in VALID_MODES:
        raise ValueError("模式僅支援：auto、workplace、dating。")
    group.default_mode = clean
    db.commit()
    db.refresh(group)
    return group


def list_group_members(db: Session, group_id: str) -> list[tuple[User, str]]:
    stmt = (
        select(User, GroupMember.role)
        .join(GroupMember, GroupMember.user_id == User.id)
        .where(GroupMember.group_id == group_id)
        .order_by(GroupMember.joined_at.asc())
    )
    return [(u, role) for u, role in db.execute(stmt).all()]

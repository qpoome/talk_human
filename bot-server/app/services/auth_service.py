from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.i18n import tr
from ..core.security import (
    generate_short_code,
    generate_user_id,
    hash_password,
    verify_password,
)
from .relay_service import leave
from ..models import LoginToken, PlatformIdentity, User, utcnow

USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def get_user_by_id(db: Session, user_id: str) -> User | None:
    return db.get(User, user_id)


def get_user_by_platform(
    db: Session, platform: str, platform_user_id: str
) -> User | None:
    stmt = (
        select(User)
        .join(PlatformIdentity, PlatformIdentity.user_id == User.id)
        .where(
            PlatformIdentity.platform == platform.lower(),
            PlatformIdentity.platform_user_id == platform_user_id,
        )
    )
    return db.scalar(stmt)


def list_user_identities(db: Session, user_id: str) -> list[PlatformIdentity]:
    stmt = (
        select(PlatformIdentity)
        .where(PlatformIdentity.user_id == user_id)
        .order_by(PlatformIdentity.linked_at.asc())
    )
    return list(db.scalars(stmt).all())


def register_user(
    db: Session, username: str, display_name: str, password: str
) -> User:
    clean_username = username.strip().lower()
    if not USERNAME_RE.match(clean_username):
        raise ValueError(tr("auth.username"))
    if len(password) < 6:
        raise ValueError(tr("auth.password"))

    existing = db.scalar(select(User).where(User.username == clean_username))
    if existing:
        raise ValueError(tr("auth.taken", clean_username))

    user = User(
        id=generate_user_id(),
        username=clean_username,
        display_name=(display_name.strip() or clean_username)[:100],
        password_hash=hash_password(password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def authenticate_user(db: Session, username: str, password: str) -> User | None:
    clean_username = username.strip().lower()
    user = db.scalar(select(User).where(User.username == clean_username))
    if not user:
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user


def link_platform_identity(
    db: Session,
    user: User,
    platform: str,
    platform_user_id: str,
    platform_display_name: str | None = None,
) -> PlatformIdentity:
    norm_platform = platform.lower().strip()
    existing = db.scalar(
        select(PlatformIdentity).where(
            PlatformIdentity.platform == norm_platform,
            PlatformIdentity.platform_user_id == platform_user_id,
        )
    )
    if existing:
        if existing.user_id != user.id:
            leave(db, existing.user_id)
        existing.user_id = user.id
        if platform_display_name:
            existing.platform_display_name = platform_display_name[:100]
        existing.linked_at = utcnow()
        db.commit()
        db.refresh(existing)
        return existing

    identity = PlatformIdentity(
        user_id=user.id,
        platform=norm_platform,
        platform_user_id=platform_user_id,
        platform_display_name=(platform_display_name[:100] if platform_display_name else None),
    )
    db.add(identity)
    db.commit()
    db.refresh(identity)
    return identity


def unlink_platform_identity(db: Session, platform: str, platform_user_id: str) -> bool:
    existing = db.scalar(
        select(PlatformIdentity).where(
            PlatformIdentity.platform == platform.lower().strip(),
            PlatformIdentity.platform_user_id == platform_user_id,
        )
    )
    if not existing:
        return False
    leave(db, existing.user_id)
    db.delete(existing)
    db.commit()
    return True


def find_or_create_oauth_user(
    db: Session,
    platform: str,
    platform_user_id: str,
    display_name: str,
) -> User:
    """Used by LINE Login / Slack OAuth when user logs in directly without local password."""
    existing_user = get_user_by_platform(db, platform, platform_user_id)
    if existing_user:
        return existing_user

    base_slug = re.sub(r"[^a-zA-Z0-9_.-]", "", f"{platform}_{platform_user_id[:10]}").lower()
    if len(base_slug) < 3:
        base_slug = f"{platform}_{generate_short_code(6).lower()}"
    username = base_slug[:32]
    while db.scalar(select(User).where(User.username == username)):
        username = f"{base_slug[:24]}_{generate_short_code(5).lower()}"

    user = User(
        id=generate_user_id(),
        username=username,
        display_name=(display_name.strip() or username)[:100],
        password_hash=hash_password(generate_short_code(24)),
    )
    db.add(user)
    db.flush()
    link_platform_identity(db, user, platform, platform_user_id, display_name)
    return user


def create_bot_to_web_token(
    db: Session,
    platform: str,
    platform_user_id: str,
    ttl_minutes: int = 10,
) -> LoginToken:
    code = generate_short_code(8)
    token = LoginToken(
        code=code,
        flow="bot_to_web",
        platform=platform.lower().strip(),
        platform_user_id=platform_user_id,
        expires_at=utcnow() + timedelta(minutes=ttl_minutes),
    )
    db.add(token)
    db.commit()
    db.refresh(token)
    return token


def create_web_to_bot_token(
    db: Session,
    user_id: str,
    ttl_minutes: int = 10,
) -> LoginToken:
    code = generate_short_code(8)
    token = LoginToken(
        code=code,
        flow="web_to_bot",
        user_id=user_id,
        expires_at=utcnow() + timedelta(minutes=ttl_minutes),
    )
    db.add(token)
    db.commit()
    db.refresh(token)
    return token


def get_valid_token(db: Session, code: str, expected_flow: str) -> LoginToken | None:
    clean_code = code.strip().upper()
    token = db.get(LoginToken, clean_code)
    if not token:
        return None
    if token.flow != expected_flow:
        return None
    if token.used_at is not None:
        return None
    if _as_utc(token.expires_at) < utcnow():
        return None
    return token


def consume_bot_to_web_token(
    db: Session,
    code: str,
    user: User,
    platform_display_name: str | None = None,
) -> PlatformIdentity:
    token = get_valid_token(db, code, "bot_to_web")
    if not token or not token.platform or not token.platform_user_id:
        raise ValueError(tr("auth.stale"))

    token.used_at = utcnow()
    db.flush()
    return link_platform_identity(
        db,
        user=user,
        platform=token.platform,
        platform_user_id=token.platform_user_id,
        platform_display_name=platform_display_name,
    )


def consume_web_to_bot_token(
    db: Session,
    code: str,
    platform: str,
    platform_user_id: str,
    platform_display_name: str | None = None,
) -> User:
    token = get_valid_token(db, code, "web_to_bot")
    if not token or not token.user_id:
        raise ValueError(tr("auth.code"))

    user = db.get(User, token.user_id)
    if not user:
        raise ValueError(tr("auth.account"))

    token.used_at = utcnow()
    db.flush()
    link_platform_identity(
        db,
        user=user,
        platform=platform,
        platform_user_id=platform_user_id,
        platform_display_name=platform_display_name,
    )
    return user

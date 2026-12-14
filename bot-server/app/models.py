from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class DailyPeace(Base):
    """One daily tally per account and environment. No message content."""

    __tablename__ = "daily_peace"
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    simulated: Mapped[bool] = mapped_column(Boolean, primary_key=True)
    day: Mapped[str] = mapped_column(String(10), nullable=False)
    count: Mapped[int] = mapped_column(Integer, nullable=False)


class LocalePreference(Base):
    """A DM preference is specific to a platform identity, even before login."""

    __tablename__ = "locale_preferences"
    platform: Mapped[str] = mapped_column(String(32), primary_key=True)
    platform_user_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    locale: Mapped[str] = mapped_column(String(8), nullable=False)


class User(Base):
    """Unified cross-platform user account shared across LINE, Slack, etc."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    active_group_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("groups.id", ondelete="SET NULL", use_alter=True, name="fk_users_active_group"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    peace_counts: Mapped[list[DailyPeace]] = relationship(cascade="all, delete-orphan")
    identities: Mapped[list[PlatformIdentity]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    memberships: Mapped[list[GroupMember]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class PlatformIdentity(Base):
    """Links a platform-specific identity (LINE userId, Slack user_id, etc.) to a unified User."""

    __tablename__ = "platform_identities"
    __table_args__ = (
        UniqueConstraint("platform", "platform_user_id", name="uq_platform_user"),
        Index("ix_platform_lookup", "platform", "platform_user_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    platform: Mapped[str] = mapped_column(String(32), nullable=False)  # line | slack | telegram | messenger
    platform_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    platform_display_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    linked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    user: Mapped[User] = relationship(back_populates="identities")


class LoginToken(Base):
    """
    One-time short-lived binding/login token supporting both flows:
    - bot_to_web: Bot generates token for (platform, platform_user_id); user opens link & logs in.
    - web_to_bot: Logged-in web user generates token for user_id; user sends /bind <code> in a private chat.
    """

    __tablename__ = "login_tokens"

    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    flow: Mapped[str] = mapped_column(String(16), nullable=False)  # bot_to_web | web_to_bot
    platform: Mapped[str | None] = mapped_column(String(32), nullable=True)
    platform_user_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    user_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Group(Base):
    """
    A logical group/organization (團體), e.g., 公司群 / 專案A群 / 曖昧清單.
    Identified by a shareable group_id (e.g. grp_ab12cd34) so users can create or join groups.
    """

    __tablename__ = "groups"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    default_mode: Mapped[str] = mapped_column(String(16), default="auto", nullable=False)  # auto | workplace | dating
    owner_user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    members: Mapped[list[GroupMember]] = relationship(
        back_populates="group", cascade="all, delete-orphan"
    )
    messages: Mapped[list[MessageTurn]] = relationship(
        back_populates="group", cascade="all, delete-orphan"
    )


class GroupMember(Base):
    """Many-to-many membership between unified Users and Groups."""

    __tablename__ = "group_members"
    __table_args__ = (
        UniqueConstraint("group_id", "user_id", name="uq_group_member"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    group_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(16), default="member", nullable=False)  # owner | member
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    group: Mapped[Group] = relationship(back_populates="members")
    user: Mapped[User] = relationship(back_populates="memberships")


class MessageTurn(Base):
    """
    Per-(user_id, group_id, target_name) sliding-window conversation record.
    Stores both incoming messages (/message {姓名} ...) and user replies (/me {姓名} ...).
    """

    __tablename__ = "message_turns"
    __table_args__ = (
        Index("ix_turns_group_target_time", "group_id", "target_name", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    group_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("groups.id", ondelete="CASCADE"), nullable=False
    )
    target_name: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    speaker: Mapped[str] = mapped_column(String(16), nullable=False)  # other | me
    content: Mapped[str] = mapped_column(Text, nullable=False)
    detected_mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    briefing_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    group: Mapped[Group] = relationship(back_populates="messages")


class SystemSetting(Base):
    """Runtime-editable settings persisted in the database (messaging platforms, AI model, memory window, admin auth)."""

    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_secret: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class RelaySeat(Base):
    """One account may belong to a single two-person conversation at a time."""

    __tablename__ = "relay_seats"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    room: Mapped[str] = mapped_column(String(32), index=True)
    platform: Mapped[str] = mapped_column(String(32))
    address: Mapped[str] = mapped_column(String(128))
    simulated: Mapped[bool] = mapped_column(Boolean)
    invite: Mapped[str | None] = mapped_column(String(16), unique=True)
    invite_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    preview: Mapped[str | None] = mapped_column(Text)
    confirm_code: Mapped[str | None] = mapped_column(String(16))
    confirm_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WebhookReceipt(Base):
    """Short-lived deduplication keys. No message content or raw platform identifiers."""

    __tablename__ = "webhook_receipts"

    event_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    messenger_sender_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    messenger_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

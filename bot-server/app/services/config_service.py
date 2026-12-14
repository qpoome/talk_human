from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.i18n import tr
from ..config import Settings
from ..core.security import decrypt_secret, encrypt_secret, hash_password, verify_password
from ..models import SystemSetting, utcnow

# Keys persisted in the database system_settings and mirrored onto runtime Settings
STRING_SETTING_KEYS: dict[str, bool] = {
    # General
    "app_base_url": False,
    # AI Model
    "ai_provider": False,
    "gemini_api_key": True,
    "gemini_model": False,
    "groq_api_key": True,
    "groq_model": False,
    # LINE Messaging API + LINE Login OAuth
    "line_channel_secret": True,
    "line_channel_access_token": True,
    "line_login_channel_id": False,
    "line_login_channel_secret": True,
    # Slack Events/Slash + OAuth
    "slack_signing_secret": True,
    "slack_bot_token": True,
    "slack_client_id": False,
    "slack_client_secret": True,
    "telegram_bot_username": False,
    "telegram_bot_token": True,
    "telegram_webhook_secret": True,
    "messenger_page_id": False,
    "messenger_page_access_token": True,
    "messenger_app_secret": True,
    "messenger_verify_token": True,
}

INT_SETTING_KEYS: set[str] = {"memory_window_size"}
ADMIN_HASH_KEY = "admin_password_hash"


def mask_secret(value: str) -> str:
    clean = (value or "").strip()
    if not clean:
        return ""
    if len(clean) <= 6:
        return "•" * len(clean)
    return f"{clean[:4]}{'•' * min(10, len(clean) - 6)}{clean[-2:]}"


def apply_db_settings_to_runtime(db: Session, settings: Settings) -> None:
    """Hydrate runtime Settings with any overrides persisted in the database."""
    rows = list(db.scalars(select(SystemSetting)).all())
    for row in rows:
        if row.key in STRING_SETTING_KEYS:
            is_secret = STRING_SETTING_KEYS[row.key]
            val = decrypt_secret(row.value, settings.secret_key) if is_secret else row.value
            setattr(settings, row.key, val)
        elif row.key in INT_SETTING_KEYS:
            try:
                num = int(row.value)
                if row.key == "memory_window_size":
                    num = max(5, min(10, num))
                setattr(settings, row.key, num)
            except ValueError:
                pass


def verify_admin_password(db: Session, settings: Settings, password: str) -> bool:
    row = db.get(SystemSetting, ADMIN_HASH_KEY)
    if row and row.value:
        return verify_password(password, row.value)
    return password == settings.admin_password


def set_admin_password(db: Session, new_password: str) -> None:
    if len(new_password.strip()) < 10:
        raise ValueError(tr("config.password"))
    hashed = hash_password(new_password)
    row = db.get(SystemSetting, ADMIN_HASH_KEY)
    if row:
        row.value = hashed
        row.updated_at = utcnow()
    else:
        db.add(SystemSetting(key=ADMIN_HASH_KEY, value=hashed, is_secret=True))
    db.commit()


def get_admin_settings_view(settings: Settings) -> dict[str, Any]:
    """Return safe settings snapshot for the Admin UI (secrets masked, never raw)."""
    data: dict[str, Any] = {
        "memory_window_size": settings.memory_window_size,
        "enable_simulator": settings.enable_simulator,
        "database_dialect": "MariaDB / MySQL"
        if settings.database_url.startswith("mysql")
        else "SQLite",
    }
    for key, is_secret in STRING_SETTING_KEYS.items():
        val = str(getattr(settings, key, "") or "")
        if is_secret:
            data[key] = {
                "configured": bool(val.strip()),
                "masked": mask_secret(val),
            }
        else:
            data[key] = val
    return data


def update_runtime_settings(
    db: Session,
    settings: Settings,
    updates: dict[str, Any],
    clear_secrets: list[str] | None = None,
) -> dict[str, Any]:
    """
    Persist updated config values to the database and immediately apply them to runtime Settings.
    For secret fields, empty strings are ignored unless explicitly listed in `clear_secrets`.
    """
    clear_set = set(clear_secrets or [])

    def upsert(key: str, value: str, is_secret: bool) -> None:
        row = db.get(SystemSetting, key)
        if row:
            row.value = value
            row.is_secret = is_secret
            row.updated_at = utcnow()
        else:
            db.add(SystemSetting(key=key, value=value, is_secret=is_secret))

    for key, is_secret in STRING_SETTING_KEYS.items():
        if key in clear_set and is_secret:
            upsert(key, "", True)
            setattr(settings, key, "")
            continue
        if key not in updates or updates[key] is None:
            continue
        val = str(updates[key]).strip()
        if is_secret and not val:
            # Blank input leaves existing secret untouched
            continue
        if key == "ai_provider" and val not in ("demo", "gemini", "groq"):
            raise ValueError(tr("config.engine"))
        stored_val = encrypt_secret(val, settings.secret_key) if is_secret else val
        upsert(key, stored_val, is_secret)
        setattr(settings, key, val)

    if "memory_window_size" in updates and updates["memory_window_size"] is not None:
        try:
            win = max(5, min(10, int(updates["memory_window_size"])))
        except (TypeError, ValueError) as exc:
            raise ValueError(tr("config.window")) from exc
        upsert("memory_window_size", str(win), False)
        settings.memory_window_size = win

    db.commit()
    return get_admin_settings_view(settings)

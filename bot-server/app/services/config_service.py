from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings
from ..core.security import decrypt_secret, encrypt_secret, hash_password, verify_password
from ..models import SystemSetting, utcnow

# Keys persisted in MariaDB system_settings and mirrored onto runtime Settings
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
}

INT_SETTING_KEYS: set[str] = {"memory_window_size"}
BOOL_SETTING_KEYS: set[str] = {"enable_simulator"}
ADMIN_HASH_KEY = "admin_password_hash"


def mask_secret(value: str) -> str:
    clean = (value or "").strip()
    if not clean:
        return ""
    if len(clean) <= 6:
        return "•" * len(clean)
    return f"{clean[:4]}{'•' * min(10, len(clean) - 6)}{clean[-2:]}"


def apply_db_settings_to_runtime(db: Session, settings: Settings) -> None:
    """Hydrate runtime Settings with any overrides persisted in MariaDB."""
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
        elif row.key in BOOL_SETTING_KEYS:
            setattr(settings, row.key, row.value.strip().lower() in ("1", "true", "yes", "on"))


def verify_admin_password(db: Session, settings: Settings, password: str) -> bool:
    row = db.get(SystemSetting, ADMIN_HASH_KEY)
    if row and row.value:
        return verify_password(password, row.value)
    return password == settings.admin_password


def set_admin_password(db: Session, new_password: str) -> None:
    if len(new_password) < 6:
        raise ValueError("管理員密碼至少需要 6 碼。")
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
    Persist updated config values to MariaDB and immediately apply them to runtime Settings.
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
            raise ValueError("AI 引擎只支援：demo、gemini、groq。")
        stored_val = encrypt_secret(val, settings.secret_key) if is_secret else val
        upsert(key, stored_val, is_secret)
        setattr(settings, key, val)

    if "memory_window_size" in updates and updates["memory_window_size"] is not None:
        try:
            win = max(5, min(10, int(updates["memory_window_size"])))
        except (TypeError, ValueError) as exc:
            raise ValueError("滑動視窗大小必須為 5 ~ 10 的整數。") from exc
        upsert("memory_window_size", str(win), False)
        settings.memory_window_size = win

    if "enable_simulator" in updates and updates["enable_simulator"] is not None:
        flag = bool(updates["enable_simulator"])
        upsert("enable_simulator", "true" if flag else "false", False)
        settings.enable_simulator = flag

    db.commit()
    return get_admin_settings_view(settings)

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parent.parent / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_base_url: str = Field(default="http://127.0.0.1:8000")
    secret_key: str = Field(default="")
    admin_password: str = Field(default="")
    enable_simulator: bool = Field(default=False)

    # Local SQLite by default. Production deployments can use MariaDB.
    database_url: str = Field(
        default="sqlite:///./talk-human.db"
    )

    # Sliding window size clamped to 5..10
    memory_window_size: int = Field(default=8, ge=5, le=10)

    # AI Inference Engine
    ai_provider: str = Field(default="demo")  # demo | gemini | groq
    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-3.5-flash-lite")
    groq_api_key: str = Field(default="")
    groq_model: str = Field(default="llama-3.3-70b-versatile")

    # LINE Messaging API & LINE Login OAuth2
    line_channel_secret: str = Field(default="")
    line_channel_access_token: str = Field(default="")
    line_login_channel_id: str = Field(default="")
    line_login_channel_secret: str = Field(default="")

    # Slack Events / Slash Commands & OAuth2
    slack_signing_secret: str = Field(default="")
    slack_bot_token: str = Field(default="")
    slack_client_id: str = Field(default="")
    slack_client_secret: str = Field(default="")

    # Telegram Bot API and Facebook Messenger (one Page)
    telegram_bot_username: str = Field(default="")
    telegram_bot_token: str = Field(default="")
    telegram_webhook_secret: str = Field(default="")
    messenger_page_id: str = Field(default="")
    messenger_page_access_token: str = Field(default="")
    messenger_app_secret: str = Field(default="")
    messenger_verify_token: str = Field(default="")

    def validate_startup(self) -> None:
        if len(self.secret_key.strip()) < 32 or self.secret_key.strip() == "change-me-to-a-long-random-secret-key":
            raise RuntimeError("請設定獨立的 SECRET_KEY（至少 32 字元）。首次安裝可執行 python scripts/init_env.py。")
        if len(self.admin_password.strip()) < 10:
            raise RuntimeError("請設定 ADMIN_PASSWORD（至少 10 字元）。")

    @property
    def shared_dir(self) -> Path:
        return Path(__file__).resolve().parent.parent.parent / "shared"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()

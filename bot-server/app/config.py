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
    secret_key: str = Field(default="dev-only-change-in-production")
    admin_password: str = Field(default="admin123")
    enable_simulator: bool = Field(default=True)

    # MariaDB default connection string (utf8mb4 for full CJK & emoji support)
    database_url: str = Field(
        default="mysql+pymysql://root:root@127.0.0.1:3306/subtext_bot?charset=utf8mb4"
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

    @property
    def shared_dir(self) -> Path:
        return Path(__file__).resolve().parent.parent.parent / "shared"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()

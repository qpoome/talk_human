"""Local-only two-account demo. Does not load live credentials or connect to live services."""
import argparse
from pathlib import Path
import secrets
import sys
from tempfile import TemporaryDirectory

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings
from app.database import init_tables
from app.factory import create_app
from app.services import auth_service


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8010)
    port = parser.parse_args().port
    base = f"http://127.0.0.1:{port}"
    with TemporaryDirectory() as directory:
        settings = Settings(
            _env_file=None, app_base_url=base,
            database_url=f"sqlite:///{Path(directory).as_posix()}/sim.db",
            secret_key=secrets.token_urlsafe(48), admin_password=secrets.token_urlsafe(18),
            enable_simulator=True, memory_window_size=8, ai_provider="demo",
            gemini_api_key="", groq_api_key="", line_channel_secret="", line_channel_access_token="",
            line_login_channel_id="", line_login_channel_secret="", slack_signing_secret="",
            slack_bot_token="", slack_client_id="", slack_client_secret="",
            telegram_bot_username="", telegram_bot_token="", telegram_webhook_secret="",
            messenger_page_id="", messenger_page_access_token="", messenger_app_secret="", messenger_verify_token="",
        )
        app = create_app(settings)
        init_tables(app.state.db_engine)
        with app.state.session_factory() as db:
            for name in ("alice", "bob"):
                account = auth_service.register_user(db, name, name, secrets.token_urlsafe(24))
                for platform in ("line", "slack", "telegram", "messenger"):
                    auth_service.link_platform_identity(db, account, platform, f"U_{platform}_{name}_001")
        print(f"{base}/simulator  ·  LINE / Slack / Telegram / Messenger  ·  Alice / Bob")
        uvicorn.run(app, host="127.0.0.1", port=port, proxy_headers=False)


if __name__ == "__main__":
    main()

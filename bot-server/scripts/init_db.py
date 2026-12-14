"""
MariaDB database & table initializer.

Usage:
    cd bot-server
    python scripts/init_db.py
"""
from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy.engine import make_url

# Allow running directly as `python scripts/init_db.py`
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import get_settings  # noqa: E402
from app.database import build_engine, init_tables  # noqa: E402


def main() -> None:
    settings = get_settings()
    url = make_url(settings.database_url)

    if url.drivername.startswith("mysql"):
        import pymysql

        db_name = url.database
        if not db_name:
            raise SystemExit("DATABASE_URL 缺少資料庫名稱（例如 /subtext_bot）。")

        print(f"連線至 MariaDB {url.host}:{url.port or 3306} 檢查資料庫 `{db_name}`…")
        conn = pymysql.connect(
            host=url.host or "127.0.0.1",
            port=url.port or 3306,
            user=url.username or "root",
            password=url.password or "",
            charset="utf8mb4",
            autocommit=True,
        )
        try:
            with conn.cursor() as cur:
                cur.execute(
                    f"CREATE DATABASE IF NOT EXISTS `{db_name}` "
                    "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
                )
            print(f"✅ 資料庫 `{db_name}` 已就緒（utf8mb4_unicode_ci）。")
        finally:
            conn.close()

    engine = build_engine(settings.database_url)
    init_tables(engine)
    engine.dispose()
    print(
        "✅ 所有資料表（users, platform_identities, login_tokens, groups, group_members, "
        "message_turns, relay_seats, system_settings）已建立完成！"
    )


if __name__ == "__main__":
    main()

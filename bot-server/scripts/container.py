"""First-run credentials and SQLite live in the same persistent volume."""
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

path = Path("/data/.env")
if not path.exists():
    os.umask(0o077)
    with path.open("x", encoding="utf-8") as file:
        file.write(f"SECRET_KEY={secrets.token_urlsafe(48)}\n")
        file.write(f"ADMIN_PASSWORD={secrets.token_urlsafe(18)}\n")
load_dotenv(path)
os.environ.setdefault("DATABASE_URL", "sqlite:////data/talk-human.db")
os.execvp("uvicorn", ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"])

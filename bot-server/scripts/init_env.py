"""Create local credentials once, never replacing an existing .env."""
import secrets
from pathlib import Path

root = Path(__file__).resolve().parents[1]
contents = (root / ".env.example").read_text(encoding="utf-8")
for name, size in (("SECRET_KEY", 48), ("ADMIN_PASSWORD", 18)):
    contents = contents.replace(f"\n{name}=\n", f"\n{name}={secrets.token_urlsafe(size)}\n")
try:
    with (root / ".env").open("x", encoding="utf-8") as file:
        file.write(contents)
except FileExistsError:
    raise SystemExit("已有 .env，未覆寫。請檢查 SECRET_KEY、ADMIN_PASSWORD 和 ENABLE_SIMULATOR。")
print("已建立 .env，請私下保存。")

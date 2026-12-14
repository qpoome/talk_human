"""Skill IDs are validated on startup before use in SQL, prompts, paths or HTML."""
import re
from pathlib import Path


def discover(directory: Path) -> dict[str, str]:
    entries = {}
    for path in sorted(directory.glob("*.md")):
        key = path.stem
        if key == "router":
            continue
        if not re.fullmatch("[a-z][a-z0-9_-]{0,15}", key) or key in {"auto", "schema", "constructor"}:
            raise ValueError(f"無效的情境檔名：{path.name}")
        entries[key] = path.read_text(encoding="utf-8").strip().splitlines()[0].lstrip("# ")
    return entries


SKILLS = discover(Path(__file__).resolve().parents[3] / "shared" / "skills")
MODES = ("auto", *SKILLS)
MODE_OPTIONS = "".join(f'<option value="{mode}">{mode}</option>' for mode in MODES)

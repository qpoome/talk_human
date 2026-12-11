from __future__ import annotations

import json
from pathlib import Path

from ..schemas import ResolvedMode


class SkillLoader:
    """Reads the single-source-of-truth Markdown skills and JSON schema from ../shared/."""

    def __init__(self, shared_dir: Path) -> None:
        self.shared_dir = shared_dir
        self.skills_dir = shared_dir / "skills"
        self.schema_path = shared_dir / "schema.json"

    def read_skill(self, name: str) -> str:
        path = self.skills_dir / f"{name}.md"
        if not path.exists():
            raise FileNotFoundError(f"Skill file not found: {path}")
        return path.read_text(encoding="utf-8").strip()

    def read_schema_text(self) -> str:
        if not self.schema_path.exists():
            raise FileNotFoundError(f"Schema file not found: {self.schema_path}")
        data = json.loads(self.schema_path.read_text(encoding="utf-8"))
        return json.dumps(data, ensure_ascii=False, indent=2)

    def build_router_system_prompt(self) -> str:
        router_md = self.read_skill("router")
        return "\n\n".join(
            [
                router_md,
                "## 強制輸出限制\n僅回傳合法 JSON，不得包含 Markdown 說明或任何額外文字。",
            ]
        )

    def build_analysis_system_prompt(self, mode: ResolvedMode) -> str:
        skill_md = self.read_skill(mode)
        schema_text = self.read_schema_text()
        return "\n\n".join(
            [
                skill_md,
                f"## 統一輸出 JSON Schema（必須嚴格遵守，僅回傳純 JSON 物件）\n```json\n{schema_text}\n```",
            ]
        )

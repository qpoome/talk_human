from __future__ import annotations

import json
from pathlib import Path

from ..schemas import ResolvedMode
from .catalog import SKILLS
from .peace import PeaceTools
from .i18n import EN, current_locale


class SkillLoader:
    """Reads the single-source-of-truth Markdown skills and JSON schema from ../shared/."""

    def __init__(self, shared_dir: Path) -> None:
        self.shared_dir = shared_dir
        self.english_dir = shared_dir / "locales" / EN
        self.english_demo = json.loads((self.english_dir / "demo.json").read_text(encoding="utf-8"))
        self.humor = json.loads((shared_dir / "humor.json").read_text(encoding="utf-8"))
        self.demo = json.loads((shared_dir / "demo.json").read_text(encoding="utf-8"))
        self.peace = PeaceTools(shared_dir, self.demo["boundary"])
        self.schema_path = shared_dir / "schema.json"

    def _file(self, path: str) -> Path:
        if current_locale() == EN and (self.english_dir / path).is_file():
            return self.english_dir / path
        return self.shared_dir / path

    def read_skill(self, name: str) -> str:
        if name != "router" and name not in SKILLS:
            raise ValueError("未知情境")
        path = self._file(f"skills/{name}.md")
        if not path.exists():
            raise FileNotFoundError(f"Skill file not found: {path}")
        return path.read_text(encoding="utf-8").strip()

    def read_schema_text(self) -> str:
        if not self.schema_path.exists():
            raise FileNotFoundError(f"Schema file not found: {self.schema_path}")

        def localize(obj: dict) -> dict:
            if current_locale() == EN:
                obj.pop("description", None)
            return obj

        data = json.loads(self.schema_path.read_text(encoding="utf-8"), object_hook=localize)
        data["properties"]["detected_mode"]["enum"] = list(SKILLS)
        return json.dumps(data, ensure_ascii=False, indent=2)

    def build_router_system_prompt(self) -> str:
        router_md = self.read_skill("router")
        if current_locale() == EN:
            return router_md + "\nAvailable contexts: " + ", ".join(SKILLS)
        return "\n\n".join(
            [
                router_md,
                "所有可選情境：" + json.dumps(SKILLS, ensure_ascii=False),
                "## 強制輸出限制\n僅回傳合法 JSON，不得包含 Markdown 說明或任何額外文字。",
            ]
        )

    def build_analysis_system_prompt(self, mode: ResolvedMode) -> str:
        skill_md = self.read_skill(mode)
        schema_text = self.read_schema_text()
        return "\n\n".join(
            [
                skill_md,
                self._file("tasks/interpret.md").read_text(encoding="utf-8"),
                ("Return only JSON matching this schema." if current_locale() == EN else
                 "## 統一輸出 JSON Schema（必須嚴格遵守，僅回傳純 JSON 物件）"),
                schema_text,
            ]
        )

from __future__ import annotations

import json
import re
from pathlib import Path


class RelayRules:
    """A deterministic, conservative offline fallback shared with the web playground."""

    def __init__(self, root: Path) -> None:
        config = json.loads((root / "relay.json").read_text(encoding="utf-8"))
        self.styles = config["styles"]
        self.replacements = config["replacements"]
        self.prompt = (root / "tasks" / "relay.md").read_text(encoding="utf-8")
        self.examples = {
            line["raw"]: line["neutral"]
            for path in sorted((root / "examples").glob("*.json"))
            for line in json.loads(path.read_text(encoding="utf-8"))["lines"]
        }

    def rewrite(self, text: str, style: str) -> str:
        value = self.examples.get(text)
        if value is None:
            value = text
            for original, replacement in self.replacements:
                value = value.replace(original, replacement)
            value = re.sub(r"[！!]+", "。", value)
            value = re.sub(r"[?？]{2,}", "？", value).strip()
        if not value or not re.search(r"[\w\u3400-\u9fff]", value):
            raise ValueError("沒有可傳達的內容，請換個說法。")
        rule = self.styles[style]
        return rule.get("prefix", "") + value + rule.get("suffix", "")

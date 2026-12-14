from __future__ import annotations

import json
import re
from pathlib import Path

from .i18n import EN, ZH, language_of, tr


class RelayRules:
    """Choose examples, tone and rewrite instructions by source language."""

    def __init__(self, root: Path) -> None:
        self.rules = {}
        self.prompts = {}
        self.examples = {}
        for lang, directory in ((ZH, root), (EN, root / "locales" / EN)):
            self.rules[lang] = json.loads((directory / "relay.json").read_text(encoding="utf-8"))
            self.prompts[lang] = (directory / "tasks" / "relay.md").read_text(encoding="utf-8")
            for path in sorted((directory / "examples").glob("*.json")):
                for line in json.loads(path.read_text(encoding="utf-8"))["lines"]:
                    self.examples[line["raw"]] = line["neutral"]
        self.styles = self.rules[ZH]["styles"].keys()

    def build_prompt(self, text: str, style: str) -> str:
        lang = language_of(text)
        label = "\nTone: " if lang == EN else "\n風格要求："
        return self.prompts[lang] + label + self.rules[lang]["styles"][style]["instruction"]

    def rewrite(self, text: str, style: str) -> str:
        lang = language_of(text)
        config = self.rules[lang]
        value = self.examples.get(text)
        if value is None:
            value = text
            for original, replacement in config["replacements"]:
                if lang == EN:
                    value = re.sub(original, replacement, value, flags=re.I)
                else:
                    value = value.replace(original, replacement)
            if lang == EN:
                value = re.sub(r"[?!]*\?[?!]*", "?", value)
                value = re.sub("!+", ".", value).strip()
                if value != text:
                    value = re.sub("^[a-z]", lambda m: m[0].upper(), value)
            else:
                value = re.sub(r"[！!]+", "。", value)
                value = re.sub(r"[?？]{2,}", "？", value).strip()
        if not any(ch.isalnum() for ch in value):
            raise ValueError(tr("engine.empty"))
        rule = config["styles"][style]
        return rule.get("prefix", "") + value + rule.get("suffix", "")

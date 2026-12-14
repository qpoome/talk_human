"""Offline wordplay and scoring. No network calls, user profiles or chat logs."""
import json
import re
from pathlib import Path

from .i18n import current_locale, tr


class PeaceTools:
    def __init__(self, root: Path, boundary: str):
        self.data = json.loads((root / "peace.json").read_text(encoding="utf-8"))
        self.boundary = re.compile(boundary, re.I)

    def score(self, text: str) -> int | None:
        if not text.strip() or self.boundary.search(text):
            return None
        cost = sum(rule["cost"] for rule in self.data["rules"] if re.search(rule["pattern"], text, re.I))
        return max(0, 100 - cost)

    def compare(self, original: str, final: str) -> tuple[str, bool]:
        before, after = self.score(original), self.score(final)
        if before is None or after is None:
            return tr("ui.peaceSpace"), False
        return tr("peace.change", before, after), after > before

    def popcorn(self, content: str) -> str:
        parts = [line.strip() for line in re.split(r"[|｜\n]", content)]
        if len(parts) != 2 or not all(parts):
            return tr("peace.popcornUsage")
        lang = current_locale()
        if any(self.boundary.search(line) for line in parts):
            return self.data["boundary"][lang]
        left, right = parts
        for topic in self.data["spectator"]:
            a, b = re.compile(topic["a"], re.I), re.compile(topic["b"], re.I)
            if (a.search(left) and b.search(right)) or (a.search(right) and b.search(left)):
                return "🍿 " + topic[lang]
        return "🍿 " + self.data["fallback"][lang]

    def decode(self, mode: str, text: str) -> str:
        lang = current_locale()
        if self.boundary.search(text):
            return self.data["boundary"][lang]
        match = next((item for item in self.data[mode] if re.search(item["pattern"], text, re.I)), None)
        result = (match or self.data["unknown"])[lang]
        labels = (mode + "First", mode + "Second") if match else ("lensUnknown", "lensCheck")
        lines = [tr("ui." + mode)]
        for key, field in zip((*labels, "lensReply"), ("first", "second", "reply")):
            lines.append(tr("ui." + key) + "\n" + result[field])
        if mode == "culture" and match:
            lines.append(tr("ui.lensDisclaimer"))
        return "\n\n".join(lines)

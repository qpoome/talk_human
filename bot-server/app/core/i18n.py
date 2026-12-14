"""Request-local UI language. Relay output always follows the input text."""
import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

ZH = "zh-TW"
EN = "en-US"
_language = ContextVar("language", default=ZH)
_root = Path(__file__).resolve().parents[3] / "shared" / "locales"


def _catalog(lang: str) -> dict[str, str]:
    messages = {}
    for prefix, name in [("", "bot"), ("web.", "web"), ("ui.", "ui")]:
        data = json.loads((_root / lang / f"{name}.json").read_text(encoding="utf-8"))
        messages.update({prefix + k: v for k, v in data.items()})
    return messages


_messages = {lang: _catalog(lang) for lang in (ZH, EN)}


def resolve_locale(value: str) -> str | None:
    return {"zh": ZH, "en": EN}.get(re.split("[-_]", value.lower(), maxsplit=1)[0])


def current_locale() -> str:
    return _language.get()


@contextmanager
def using_locale(language: str) -> Iterator[None]:
    token = _language.set(language)
    try:
        yield
    finally:
        _language.reset(token)


def language_of(text: str) -> str:
    if re.search(r"[\u3400-\u9fff\U00020000-\U000323af]", text):
        return ZH
    return EN if re.search("[a-zA-Z]", text) else current_locale()


def tr(key: str, *values: object) -> str:
    template = _messages[current_locale()].get(key, _messages[ZH][key])
    return template.format(*values) if values else template

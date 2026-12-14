from __future__ import annotations

import json
import re
from typing import Any

from .i18n import tr
from .catalog import SKILLS
from ..schemas import RadarItem, RadarLevel, ResolvedMode, RouterResult, SubtextBriefing, SuggestedReply


def _repair_json_text(text: str) -> str:
    """Repair unescaped newlines/control chars inside JSON strings and trailing commas."""
    out: list[str] = []
    in_string = False
    escaped = False

    for ch in text:
        if in_string:
            if escaped:
                out.append(ch)
                escaped = False
            elif ch == "\\":
                out.append(ch)
                escaped = True
            elif ch == '"':
                out.append(ch)
                in_string = False
            elif ch == "\n":
                out.append("\\n")
            elif ch == "\r":
                out.append("\\r")
            elif ch == "\t":
                out.append("\\t")
            elif ord(ch) < 0x20:
                out.append(" ")
            else:
                out.append(ch)
        else:
            if ch == '"':
                in_string = True
            out.append(ch)

    repaired = "".join(out)
    return re.sub(r",\s*([}\]])", r"\1", repaired)


def _try_parse_object(text: str) -> dict[str, Any] | None:
    for candidate in (text, _repair_json_text(text)):
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
    return None


def _extract_first_balanced_object(text: str) -> str | None:
    start = text.find("{")
    if start == -1:
        return None
    depth = 0
    in_string = False
    escaped = False
    for idx in range(start, len(text)):
        ch = text[idx]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : idx + 1]
    return None


def extract_json_object(raw: str) -> dict[str, Any]:
    # Strip BOM and <think>...</think> blocks emitted by reasoning models (e.g. Qwen3)
    trimmed = re.sub(r"<think>[\s\S]*?</think>", "", raw.lstrip("\ufeff"), flags=re.IGNORECASE).strip()
    if not trimmed:
        raise ValueError(tr("parse.empty"))

    # 1. Direct JSON (raw + repaired)
    direct = _try_parse_object(trimmed)
    if direct is not None:
        return direct

    # 2. Markdown code fence
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", trimmed, re.IGNORECASE)
    if fence:
        fenced = _try_parse_object(fence.group(1).strip())
        if fenced is not None:
            return fenced

    # 3. First balanced `{ ... }` object
    balanced = _extract_first_balanced_object(trimmed)
    if balanced:
        parsed = _try_parse_object(balanced)
        if parsed is not None:
            return parsed

    # 4. Outermost braces fallback
    start = trimmed.find("{")
    end = trimmed.rfind("}")
    if start != -1 and end > start:
        outermost = _try_parse_object(trimmed[start : end + 1])
        if outermost is not None:
            return outermost

    tail = f" … {trimmed[-80:]}" if len(trimmed) > 160 else ""
    raise ValueError(tr("parse.invalid", trimmed[:100], tail))


def _clamp_score(val: Any) -> int:
    try:
        num = int(round(float(val)))
    except (TypeError, ValueError):
        return 50
    return max(0, min(100, num))


def _derive_level(score: int) -> RadarLevel:
    if score >= 71:
        return "high"
    if score >= 36:
        return "medium"
    return "low"


def parse_router_result(raw: str) -> RouterResult:
    obj = extract_json_object(raw)
    raw_mode = str(obj.get("mode", "")).strip().lower()
    mode: ResolvedMode = raw_mode if raw_mode in SKILLS else "workplace"
    confidence = _clamp_score(obj.get("confidence", 75))
    reason = str(obj.get("reason") or "").strip() or (
        tr("parse.mode", mode)
    )
    return RouterResult(mode=mode, confidence=confidence, reason=reason)


def parse_briefing_result(raw: str, fallback_mode: ResolvedMode) -> SubtextBriefing:
    obj = extract_json_object(raw)

    raw_mode = str(obj.get("detected_mode", fallback_mode)).strip().lower()
    detected_mode: ResolvedMode = (
        raw_mode if raw_mode in SKILLS else fallback_mode
    )

    truth = str(obj.get("truth") or "").strip() or tr("parse.intent")
    core_intent = str(obj.get("core_intent") or "").strip() or truth

    raw_actions = obj.get("action_items") if isinstance(obj.get("action_items"), list) else []
    action_items = [str(item).strip() for item in raw_actions if str(item).strip()][:3]
    if not action_items:
        action_items = [tr("parse.facts")]

    raw_radar = obj.get("radar") if isinstance(obj.get("radar"), list) else []
    radar: list[RadarItem] = []
    for entry in raw_radar:
        if not isinstance(entry, dict):
            continue
        label = str(entry.get("label") or "").strip()
        if not label:
            continue
        score = _clamp_score(entry.get("score", 50))
        raw_level = str(entry.get("level") or "").strip().lower()
        level: RadarLevel = (
            raw_level if raw_level in ("low", "medium", "high") else _derive_level(score)  # type: ignore[assignment]
        )
        note = str(entry.get("note") or "").strip() or None
        radar.append(RadarItem(label=label, score=score, level=level, note=note))
    radar = radar[:4]
    if not radar:
        radar.append(
            RadarItem(
                label=tr("parse.noise"),
                score=60,
                level="medium",
            )
        )

    raw_replies = (
        obj.get("suggested_replies") if isinstance(obj.get("suggested_replies"), list) else []
    )
    suggested_replies: list[SuggestedReply] = []
    for entry in raw_replies:
        if not isinstance(entry, dict):
            continue
        style = str(entry.get("style") or tr("parse.reply")).strip()
        text = str(entry.get("text") or "").strip()
        if not text:
            continue
        suggested_replies.append(SuggestedReply(style=style, text=text))
    suggested_replies = suggested_replies[:3]
    if not suggested_replies:
        suggested_replies.append(
            SuggestedReply(
                style=tr("parse.calm"),
                text=tr("parse.confirm"),
            )
        )

    return SubtextBriefing(
        detected_mode=detected_mode,
        truth=truth,
        core_intent=core_intent,
        action_items=action_items,
        radar=radar,
        suggested_replies=suggested_replies,
    )

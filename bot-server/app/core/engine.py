from __future__ import annotations

import asyncio
import json
import logging
import re
import time

import httpx

from ..config import Settings
from ..schemas import (
    AnalysisMode,
    AnalysisOutput,
    RadarItem,
    ResolvedMode,
    RouterResult,
    SubtextBriefing,
    SuggestedReply,
)
from .parser import parse_briefing_result, parse_router_result
from .skills import SkillLoader
from .relay import RelayRules
from .i18n import EN, current_locale, tr
from .catalog import SKILLS

logger = logging.getLogger(__name__)

GEMINI_FALLBACK_MODELS: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-3.6-flash",
    "gemini-4-hydrogen",
)
TRANSIENT_HTTP_STATUSES = {429, 500, 502, 503, 504}

GEMINI_ROUTER_SCHEMA: dict[str, object] = {
    "type": "OBJECT",
    "properties": {
        "mode": {"type": "STRING", "enum": list(SKILLS)},
        "confidence": {"type": "INTEGER"},
        "reason": {"type": "STRING"},
    },
    "required": ["mode", "confidence", "reason"],
}

GEMINI_BRIEFING_SCHEMA: dict[str, object] = {
    "type": "OBJECT",
    "properties": {
        "detected_mode": {"type": "STRING", "enum": list(SKILLS)},
        "truth": {"type": "STRING"},
        "core_intent": {"type": "STRING"},
        "action_items": {"type": "ARRAY", "items": {"type": "STRING"}},
        "radar": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "label": {"type": "STRING"},
                    "score": {"type": "INTEGER"},
                    "level": {"type": "STRING", "enum": ["low", "medium", "high"]},
                    "note": {"type": "STRING"},
                },
                "required": ["label", "score", "level"],
            },
        },
        "suggested_replies": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "style": {"type": "STRING"},
                    "text": {"type": "STRING"},
                },
                "required": ["style", "text"],
            },
        },
    },
    "required": [
        "detected_mode",
        "truth",
        "core_intent",
        "action_items",
        "radar",
        "suggested_replies",
    ],
}


def _contains(text: str, keyword: str) -> bool:
    if re.fullmatch("[a-zA-Z ]+", keyword):
        return bool(re.search(r"\b" + re.escape(keyword) + r"\b", text, re.I))
    return keyword in text


class HybridEngine:
    """Unified inference engine supporting Gemini Flash, Groq, and zero-key Demo Mock mode."""

    def __init__(self, settings: Settings, skill_loader: SkillLoader) -> None:
        self.settings = settings
        self.skills = skill_loader
        self.relay = RelayRules(skill_loader.shared_dir)

    async def rewrite(self, text: str, style: str = "neutral") -> str:
        if style not in self.relay.styles or not 1 <= len(text.strip()) <= 1500:
            raise ValueError(tr("engine.invalid"))
        provider = self.settings.ai_provider.strip().lower()
        if provider == "demo":
            result = self.relay.rewrite(text, style)
        else:
            prompt = self.relay.build_prompt(text, style)
            raw, _ = await self._call_provider(
                provider, prompt, json.dumps({"message": text}, ensure_ascii=False), schema_kind="relay"
            )
            data = json.loads(raw)
            if not isinstance(data, dict) or set(data) != {"text"} or not isinstance(data["text"], str):
                raise ValueError(tr("engine.invalidOutput"))
            result = data["text"].strip()
        if not 1 <= len(result) <= 1800:
            raise ValueError(tr("engine.length"))
        return result

    async def analyze(
        self,
        context_prompt: str,
        latest_message: str,
        requested_mode: AnalysisMode,
        window_turns_used: int,
    ) -> AnalysisOutput:
        start = time.perf_counter()
        provider = self.settings.ai_provider.strip().lower()

        boundary = re.search(self.skills.demo["boundary"], latest_message, re.IGNORECASE)
        if boundary or provider == "demo" or (
            provider == "gemini" and not self.settings.gemini_api_key.strip()
        ) or (
            provider == "groq" and not self.settings.groq_api_key.strip()
        ):
            router_res: RouterResult | None = None
            if requested_mode == "auto":
                router_res = self._heuristic_route(latest_message, context_prompt)
                resolved_mode: ResolvedMode = router_res.mode
            else:
                resolved_mode = requested_mode

            briefing = self._demo_briefing(latest_message, resolved_mode)
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            return AnalysisOutput(
                briefing=briefing,
                router=router_res,
                provider="demo",
                model_label=tr("engine.boundary") if boundary else tr("engine.demo"),
                latency_ms=elapsed_ms,
                window_turns_used=window_turns_used,
            )

        router_result: RouterResult | None = None
        if requested_mode == "auto":
            raw_router, _ = await self._call_provider(
                provider,
                self.skills.build_router_system_prompt(),
                context_prompt,
                schema_kind="router",
            )
            router_result = parse_router_result(raw_router)
            resolved_mode = router_result.mode
        else:
            resolved_mode = requested_mode

        raw_briefing, used_model = await self._call_provider(
            provider,
            self.skills.build_analysis_system_prompt(resolved_mode),
            context_prompt,
            schema_kind="briefing",
        )
        briefing = parse_briefing_result(raw_briefing, resolved_mode)
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        if provider == "gemini":
            suffix = tr("engine.fallback") if used_model != self.settings.gemini_model else ""
            model_label = f"Gemini · {used_model}{suffix}"
        else:
            model_label = f"Groq · {used_model}"

        return AnalysisOutput(
            briefing=briefing,
            router=router_result,
            provider=provider,
            model_label=model_label,
            latency_ms=elapsed_ms,
            window_turns_used=window_turns_used,
        )

    async def _call_provider(
        self,
        provider: str,
        system_prompt: str,
        user_prompt: str,
        schema_kind: str = "briefing",
    ) -> tuple[str, str]:
        if provider == "gemini":
            return await self._call_gemini(system_prompt, user_prompt, schema_kind=schema_kind)
        if provider == "groq":
            return await self._call_groq(system_prompt, user_prompt), self.settings.groq_model
        raise ValueError(tr("engine.provider", provider))

    async def _call_gemini(
        self,
        system_prompt: str,
        user_prompt: str,
        schema_kind: str = "briefing",
    ) -> tuple[str, str]:
        primary = self.settings.gemini_model.strip() or GEMINI_FALLBACK_MODELS[0]
        candidates = [primary, *(m for m in GEMINI_FALLBACK_MODELS if m != primary)]

        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": 0.4,
                "maxOutputTokens": 8192,
                "responseMimeType": "application/json",
                "responseSchema": (
                    {"type": "OBJECT", "properties": {"text": {"type": "STRING"}}, "required": ["text"]}
                    if schema_kind == "relay" else
                    GEMINI_ROUTER_SCHEMA if schema_kind == "router" else GEMINI_BRIEFING_SCHEMA
                ),
            },
        }
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self.settings.gemini_api_key.strip(),
        }

        last_status = 0
        last_err = ""

        async with httpx.AsyncClient(timeout=30.0) as client:
            for idx, model_id in enumerate(candidates):
                max_attempts = 2 if idx == 0 else 1
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent"

                for attempt in range(1, max_attempts + 1):
                    try:
                        resp = await client.post(url, headers=headers, json=payload)
                    except httpx.HTTPError as exc:
                        last_err = str(exc)
                        logger.warning("Gemini %s network error (attempt %s): %s", model_id, attempt, exc)
                        if attempt < max_attempts:
                            await asyncio.sleep(1.2)
                            continue
                        break

                    if resp.status_code == 200:
                        data = resp.json()
                        parts = (
                            data.get("candidates", [{}])[0]
                            .get("content", {})
                            .get("parts", [])
                        )
                        non_thought = "".join(
                            str(p.get("text", ""))
                            for p in parts
                            if isinstance(p, dict) and not p.get("thought") and p.get("text")
                        ).strip()
                        fallback = "".join(
                            str(p.get("text", ""))
                            for p in parts
                            if isinstance(p, dict) and p.get("text")
                        ).strip()
                        text = non_thought or fallback
                        if not text:
                            raise ValueError(tr("engine.gemini"))
                        return text, model_id

                    last_status = resp.status_code
                    last_err = resp.text[:220]
                    is_transient = resp.status_code in TRANSIENT_HTTP_STATUSES
                    is_unavailable_model = resp.status_code == 404

                    if is_transient and attempt < max_attempts:
                        logger.warning(
                            "Gemini %s returned HTTP %s; retrying after 1.2s",
                            model_id,
                            resp.status_code,
                        )
                        await asyncio.sleep(1.2)
                        continue

                    if is_transient or is_unavailable_model:
                        logger.warning(
                            "Gemini %s returned HTTP %s; falling back to next Gemini model",
                            model_id,
                            resp.status_code,
                        )
                        break

                    resp.raise_for_status()

        if last_status in (429, 503):
            raise RuntimeError(
                tr("engine.busy", last_status)
            )
        raise RuntimeError(tr("engine.error", last_status, last_err))

    async def _call_groq(self, system_prompt: str, user_prompt: str) -> str:
        payload = {
            "model": self.settings.groq_model,
            "temperature": 0.4,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.settings.groq_api_key.strip()}",
                },
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
        text = data.get("choices", [{}])[0].get("message", {}).get("content", "")
        if not text:
            raise ValueError(tr("engine.groq"))
        return str(text)

    def _heuristic_route(self, latest: str, context: str) -> RouterResult:
        for text in (latest, context):
            hits = {
                key: sum(_contains(text, word) for word in words)
                for key, words in self.skills.demo["keywords"].items() if key in SKILLS
            }
            mode = max(hits, key=hits.get)
            if hits[mode]:
                return RouterResult(mode=mode, confidence=min(90, 45 + hits[mode] * 10),
                                    reason=tr("engine.keyword", self.skills.read_skill(mode).splitlines()[0].lstrip('# ')))
        return RouterResult(mode="general", confidence=0, reason=tr("engine.general"))

    def _demo_briefing(self, message: str, mode: ResolvedMode) -> SubtextBriefing:
        pack = self.skills.english_demo if current_locale() == EN else self.skills.demo
        if re.search(self.skills.demo["boundary"], message, re.IGNORECASE):
            return SubtextBriefing(detected_mode=mode, **pack["refusal"])
        for cue in self.skills.demo["cases"]:
            if re.search(cue["pattern"], message, re.I):
                case = next(c for c in pack["cases"] if c["id"] == cue["id"])
                base = pack["uncertain"]
                return SubtextBriefing(
                    detected_mode=mode, truth=case["truth"], core_intent=case["intent"],
                    radar=base["radar"], action_items=[tr("engine.optional")],
                    suggested_replies=[{"style": tr("engine.clarify"), "text": case["reply"]}, base["suggested_replies"][0]],
                )
        if mode != "workplace" or not any(_contains(message, w) for w in self.skills.demo["keywords"]["workplace"]):
            return SubtextBriefing(detected_mode=mode, **pack["uncertain"])

        if current_locale() == EN:
            return SubtextBriefing(detected_mode=mode, **pack["workplace"])

        urgent = bool(re.search(r"急|明天|馬上|盡快|老闆|意外|再想想", message))
        return SubtextBriefing(
            detected_mode="workplace",
            truth="訊息涉及工作事項，請以原文的要求和時間為準。",
            core_intent="可以確認具體需求和期限，目前無法判定責任歸屬。",
            action_items=[
                "先請對方明確列出修改重點或目標範圍，避免盲改做白工。",
                "用書面同步可行時程與優先順序，留存溝通紀錄。",
            ],
            radar=[
                RadarItem(
                    label="情緒雜訊值",
                    score=82 if urgent else 55,
                    level="high" if urgent else "medium",
                    note="帶施壓或催促語氣" if urgent else "Demo 模擬估算",
                ),
                RadarItem(
                    label="甩鍋指數",
                    score=85 if urgent else 60,
                    level="high" if urgent else "medium",
                    note="需求邊界仍偏模糊",
                ),
                RadarItem(
                    label="真實急迫度",
                    score=65 if urgent else 38,
                    level="medium",
                    note="需對齊具體截止時間",
                ),
            ],
            suggested_replies=[
                SuggestedReply(
                    style="專業對齊版",
                    text="收到！為了確保交付完全符合預期，方便先確認這次最核心的 2～3 個修改重點與截止時間嗎？確認後我立即排入處理。",
                ),
                SuggestedReply(
                    style="佛系保命版",
                    text="了解，謝謝提醒！我先盤點一下手邊最新版本的進度，整理好具體項目後馬上同步給您確認。",
                ),
                SuggestedReply(
                    style="溫和設界線版",
                    text="明白這案子很重要。目前手邊還有原定任務在進行，若這項需要優先處理，方便協助確認要調整哪一項的時程嗎？",
                ),
            ],
        )

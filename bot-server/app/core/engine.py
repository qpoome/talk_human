from __future__ import annotations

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


class HybridEngine:
    """Unified inference engine supporting Gemini Flash, Groq, and zero-key Demo Mock mode."""

    def __init__(self, settings: Settings, skill_loader: SkillLoader) -> None:
        self.settings = settings
        self.skills = skill_loader

    async def analyze(
        self,
        context_prompt: str,
        latest_message: str,
        requested_mode: AnalysisMode,
        window_turns_used: int,
    ) -> AnalysisOutput:
        start = time.perf_counter()
        provider = self.settings.ai_provider.strip().lower()

        if provider == "demo" or (
            provider == "gemini" and not self.settings.gemini_api_key.strip()
        ) or (
            provider == "groq" and not self.settings.groq_api_key.strip()
        ):
            router_res: RouterResult | None = None
            if requested_mode == "auto":
                router_res = self._heuristic_route(context_prompt)
                resolved_mode: ResolvedMode = router_res.mode
            else:
                resolved_mode = requested_mode

            briefing = self._demo_briefing(latest_message, resolved_mode)
            elapsed_ms = int((time.perf_counter() - start) * 1000)
            return AnalysisOutput(
                briefing=briefing,
                router=router_res,
                provider="demo",
                model_label="Demo 模擬引擎（未設定 API Key）",
                latency_ms=elapsed_ms,
                window_turns_used=window_turns_used,
            )

        router_result: RouterResult | None = None
        if requested_mode == "auto":
            raw_router = await self._call_provider(
                provider,
                self.skills.build_router_system_prompt(),
                context_prompt,
            )
            router_result = parse_router_result(raw_router)
            resolved_mode = router_result.mode
        else:
            resolved_mode = requested_mode

        raw_briefing = await self._call_provider(
            provider,
            self.skills.build_analysis_system_prompt(resolved_mode),
            context_prompt,
        )
        briefing = parse_briefing_result(raw_briefing, resolved_mode)
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        model_label = (
            f"Gemini · {self.settings.gemini_model}"
            if provider == "gemini"
            else f"Groq · {self.settings.groq_model}"
        )

        return AnalysisOutput(
            briefing=briefing,
            router=router_result,
            provider=provider,
            model_label=model_label,
            latency_ms=elapsed_ms,
            window_turns_used=window_turns_used,
        )

    async def _call_provider(self, provider: str, system_prompt: str, user_prompt: str) -> str:
        if provider == "gemini":
            return await self._call_gemini(system_prompt, user_prompt)
        if provider == "groq":
            return await self._call_groq(system_prompt, user_prompt)
        raise ValueError(f"不支援的 AI_PROVIDER: {provider}")

    async def _call_gemini(self, system_prompt: str, user_prompt: str) -> str:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.settings.gemini_model}:generateContent"
        )
        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {
                "temperature": 0.4,
                "responseMimeType": "application/json",
            },
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                url,
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": self.settings.gemini_api_key.strip(),
                },
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
        text = (
            data.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "")
        )
        if not text:
            raise ValueError("Gemini API 未回傳內容。")
        return str(text)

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
            raise ValueError("Groq API 未回傳內容。")
        return str(text)

    @staticmethod
    def _heuristic_route(text: str) -> RouterResult:
        dating_kw = [
            "約會", "週末", "想你", "喜歡", "曖昧", "拉麵", "吃飯", "不用管我",
            "沒關係", "陪你", "電影", "早安", "晚安", "約嗎", "生氣", "哄",
        ]
        workplace_kw = [
            "主管", "老闆", "客戶", "開會", "簡報", "專案", "報表", "進度",
            "加班", "KPI", "交付", "同事", "PM", "急件", "需求", "上線",
        ]
        d_hits = sum(1 for kw in dating_kw if kw in text)
        w_hits = sum(1 for kw in workplace_kw if kw in text)
        if d_hits > w_hits:
            return RouterResult(
                mode="dating",
                confidence=min(95, 72 + d_hits * 6),
                reason="偵測到情感互動、邀約或關係試探語境（Demo 路由）",
            )
        return RouterResult(
            mode="workplace",
            confidence=min(95, 74 + w_hits * 6),
            reason="偵測到職場任務、協作或壓力溝通語境（Demo 路由）",
        )

    @staticmethod
    def _demo_briefing(message: str, mode: ResolvedMode) -> SubtextBriefing:
        if mode == "dating":
            defensive = bool(re.search(r"不用|沒關係|隨便|都好|算了", message))
            return SubtextBriefing(
                detected_mode="dating",
                truth=(
                    "表面說「不用／沒關係」，背後多半帶著一點期待或小小在意，希望你主動給出確認。"
                    if defensive
                    else "對方願意主動拋出話題與細節，正在觀察你的接球意願與互動溫度。"
                ),
                core_intent="重點不在字面結論，而在確認你的態度並延續互動節奏。",
                action_items=[
                    "先正面接住對方提到的情緒或線索，避免只回「好喔」「嗯嗯」。",
                    "順勢拋出一個輕鬆具體的下一步邀約或提問。",
                ],
                radar=[
                    RadarItem(
                        label="曖昧丟球率",
                        score=68 if defensive else 84,
                        level="medium" if defensive else "high",
                        note="Demo 模擬估算",
                    ),
                    RadarItem(
                        label="反話／試探指數",
                        score=86 if defensive else 42,
                        level="high" if defensive else "medium",
                        note="偵測到退讓型字眼" if defensive else "偏向自然分享",
                    ),
                    RadarItem(
                        label="好感訊號強度",
                        score=78,
                        level="high",
                        note="願意主動展開對話",
                    ),
                ],
                suggested_replies=[
                    SuggestedReply(
                        style="幽默接球版",
                        text="聽起來背後還有下半集故事喔？剛好我今天有空，快跟我說說～",
                    ),
                    SuggestedReply(
                        style="直球升溫版",
                        text="哪有打擾，我其實一直在等你的訊息！這週末我們直接約出來邊吃邊聊吧？",
                    ),
                    SuggestedReply(
                        style="穩重留白版",
                        text="我有認真看你說的，別給自己太大壓力，有空或想聊的時候隨時找我。",
                    ),
                ],
            )

        urgent = bool(re.search(r"急|明天|馬上|盡快|老闆|意外|再想想", message))
        return SubtextBriefing(
            detected_mode="workplace",
            truth="扣除對方的焦慮與施壓修飾後，核心訴求只是確認具體交付內容與截止時程。",
            core_intent="對方可能正承受上游壓力或缺乏明確規格，把模糊要求轉為書面條列就能快速降溫止損。",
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

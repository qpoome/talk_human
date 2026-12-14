"""One-shot commentary. Never load account details, history or relay drafts into a public reply."""
import re

from ..core.engine import HybridEngine

PUBLIC_COMMANDS = {"/translate", "/corporate", "/roast", "/explain"}


def public_text(text: str, mentioned: bool = False) -> str | None:
    text = text.strip()
    if text.startswith("@講人話 "):
        text = text[len("@講人話 "):].strip()
        mentioned = True
    if not text:
        return None
    if text.split()[0].lower() in PUBLIC_COMMANDS:
        return text
    if mentioned and not text.startswith("/"):
        return "/translate " + text
    return None


async def narrate(engine: HybridEngine, cmd: str, content: str) -> str:
    if not 1 <= len(content) <= 1500:
        return f"用法：{cmd} 訊息（1～1500 字）"
    if cmd == "/roast":
        # Keep the joke about the wording, never guess the sender's character.
        if re.search(engine.skills.demo["boundary"], content, re.I):
            return "這句先不吐槽，請尊重對方的界線。"
        if re.search("順手|簡單|一下|很快", content):
            return "🍿 旁白：偵測到「一下」這個時間單位，換算成工時仍是未解之謎。"
        if re.search("最後一場|再一局", content):
            return "🍿 旁白：最後一場，可能是今晚最有續集潛力的一句話。"
        if re.search("隨便|都可以|都好", content):
            return "🍿 旁白：選項有無限多個，答案暫時保密。"
        return f"🍿 旁白：本句共 {len(content)} 字，雙方都看得懂的部分還在統計中。"
    try:
        if cmd == "/explain":
            result = await engine.analyze("待解讀的單句：" + content, content, "auto", 0)
            return f"字面重點｜{result.briefing.truth}\n可能解讀｜{result.briefing.core_intent}"
        return "🕊 " + await engine.rewrite(content, "corporate" if cmd == "/corporate" else "neutral")
    except Exception:
        return "這次無法完成翻譯，請稍後再試。"

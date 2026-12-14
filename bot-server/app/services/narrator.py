"""One-shot commentary. Never load account details, history or relay drafts into a public reply."""
import re

from ..core.engine import HybridEngine
from ..core.i18n import ZH, current_locale, resolve_locale, tr, using_locale

LOCAL_COMMANDS = {"/peace", "/popcorn", "/office", "/culture", "/roast"}
PUBLIC_COMMANDS = {"/translate", "/corporate", "/explain"} | LOCAL_COMMANDS


def public_text(text: str, mentioned: bool = False) -> str | None:
    text = text.strip()
    mention = re.match(r"^@(?:講人話|talk[ -]?human)\s+", text, re.I)
    if mention:
        text = text[mention.end():].strip()
        mentioned = True
    if not text:
        return None
    if text.split()[0].lower() in PUBLIC_COMMANDS:
        return text
    if mentioned and not text.startswith("/"):
        return "/translate " + text
    return None


async def narrate(engine: HybridEngine, cmd: str, content: str) -> str:
    voice = current_locale()
    if cmd in LOCAL_COMMANDS and content.startswith("--"):
        flag, _, rest = content.partition(" ")
        selected = resolve_locale(flag[2:])
        if selected:
            voice, content = selected, rest.strip()
    if not 1 <= len(content) <= 1500:
        return tr("peace.popcornUsage") if cmd == "/popcorn" else tr("aside.usage", cmd)
    if cmd in LOCAL_COMMANDS and cmd != "/roast":
        tools = engine.skills.peace
        with using_locale(voice):
            if cmd == "/popcorn":
                return tools.popcorn(content)
            if cmd == "/peace":
                score = tools.score(content)
                if score is None:
                    return tools.data["boundary"][voice]
                mood = "peaceCalm" if score >= 80 else "peaceWarm" if score >= 50 else "peaceHot"
                return tr("peace.score", score, tr("ui." + mood))
            return tools.decode(cmd[1:], content)
    if cmd == "/roast":
        humor = engine.skills.humor
        if re.search(engine.skills.demo["boundary"], content, re.I):
            return humor["boundary"][voice]
        topic = next((item for item in humor["topics"] if re.search(item["pattern"], content, re.I)),
                     humor["fallback"])
        return ("🍿 旁白：" if voice == ZH else "🍿 ") + topic[voice]
    try:
        if cmd == "/explain":
            result = await engine.analyze(tr("aside.prompt") + content, content, "auto", 0)
            return tr("aside.reading", result.briefing.truth, result.briefing.core_intent)
        return "🕊 " + await engine.rewrite(content, "corporate" if cmd == "/corporate" else "neutral")
    except Exception:
        return tr("aside.failed")

from __future__ import annotations

import json
import re

from sqlalchemy.orm import Session

from ..config import Settings
from ..core.catalog import MODES
from ..core.engine import HybridEngine
from ..models import Group, User
from ..schemas import AnalysisMode, AnalysisOutput
from .narrator import PUBLIC_COMMANDS, narrate
from .relay_service import Delivery, handle_relay, parse_style
from . import auth_service, group_service, memory_service


def _render_bar(score: int, width: int = 10) -> str:
    filled = max(0, min(width, round(score / 100 * width)))
    return "█" * filled + "░" * (width - filled)


def format_briefing_reply(
    group: Group,
    target_name: str,
    output: AnalysisOutput,
) -> str:
    b = output.briefing
    mode_tag = {"workplace": "💼 職場去噪", "dating": "💘 感情互動"}.get(b.detected_mode, b.detected_mode)
    lines: list[str] = [
        f"🔍 [{group.name} · 對象：{target_name}] {mode_tag}",
        f"（引擎：{output.model_label} · 參考上下文 {output.window_turns_used} 輪 · {output.latency_ms}ms）",
    ]
    if output.router:
        lines.append(
            f"🧭 自動路由：{output.router.mode}（{output.router.confidence}%）— {output.router.reason}"
        )

    lines.extend(
        [
            "",
            f"📌 字面重點\n{b.truth}",
            "",
            f"🎯 可能解讀與下一步\n{b.core_intent}",
        ]
    )
    for idx, item in enumerate(b.action_items, start=1):
        lines.append(f"  {idx}. {item}")

    lines.append("")
    lines.append("📊 情緒／訊號雷達")
    for r in b.radar:
        note_str = f"（{r.note}）" if r.note else ""
        lines.append(f"• {r.label} {_render_bar(r.score)} {r.score}%{note_str}")

    lines.append("")
    lines.append("💬 高情商推薦回覆")
    for idx, rep in enumerate(b.suggested_replies, start=1):
        lines.append(f"{idx}. 【{rep.style}】\n{rep.text}")

    lines.append("")
    lines.append(f"💡 若已回覆，可輸入 `/me {target_name} 你的回覆` 補進短期記憶。")
    return "\n".join(lines)


def build_help_text(is_logged_in: bool) -> str:
    if not is_logged_in:
        return "\n".join(
            [
                "🗣️ 講人話（talk-human）Bot",
                "",
                "使用前請先完成登入／跨平台帳號綁定：",
                "• `/login` — 取得專屬登入／註冊連結（支援 LINE / Slack 共用帳號）",
                "• `/bind <綁定碼>` — 使用網頁入口產生的綁定碼快速綁定",
                "",
                "登入後可用 /pair invite 邀請朋友傳話，或建立團體使用 `/message {姓名} 對話內容` 進行潛台詞解析！",
            ]
        )

    return "\n".join(
        [
            "🗣️ 講人話（talk-human）Bot 指令清單",
            "",
            "【和平傳聲筒 · 限私訊】",
            "• /pair invite → 對方輸入 /pair join 邀請碼，/pair 查看配對",
            "• /relay [--風格] 內容 → 確認稿件後 /send 確認碼",
            "• /cancel 取消預覽，/unpair 解除配對",
            "• /rewrite 內容 只改寫，不傳送。風格有 neutral、polite、corporate、robot、cat",
            "",
            "【單句旁白 · 群組內公開，無記憶】",
            "• /translate 降溫、/corporate 主管版、/explain 解讀、/roast 吐槽",
            "",
            "【潛台詞解析】",
            "• `/message {姓名} 對話內容` — 在目前團體內解析該對象的訊息（自動帶入滑動視窗記憶）",
            "• `/me {姓名} 我方回覆` — 補記你回給該對象的話，讓上下文更完整",
            "• `/targets` — 查看自己在目前團體內的對象與紀錄輪數",
            "• `/history {姓名}` — 查看該對象目前的滑動視窗紀錄",
            "• `/clear {姓名}` — 清空該對象的短期記憶",
            "",
            "【團體分群管理】",
            "可選模式：" + "、".join(MODES),
            "• `/group create <團體名稱> [模式]` — 開新團體（例如：`/group create 公司群 workplace`）",
            "• `/group join <團體ID>` — 加入既有團體（例如：`/group join grp_1a2b3c4d`）",
            "• `/group use <團體ID或名稱>` — 切換目前使用中的團體",
            "• `/group list` — 列出已加入的團體與 ID",
            "• `/group mode <模式>` — 修改目前團體的預設 Skill 模式",
            "• `/group members` — 查看目前團體成員",
            "",
            "【帳號與跨平台綁定】",
            "• `/whoami` — 查看目前帳號、已綁定平台與使用中團體",
            "• `/login` — 取得登入／帳號管理連結",
            "• `/logout` — 解除目前平台的登入綁定",
        ]
    )


class BotCommandRouter:
    """Platform-agnostic command handler shared by LINE, Slack and the simulator."""

    def __init__(self, settings: Settings, engine: HybridEngine, deliver: Delivery | None = None) -> None:
        self.settings = settings
        self.engine = engine
        self.deliver = deliver

    def _login_prompt(self, db: Session, platform: str, platform_user_id: str) -> str:
        token = auth_service.create_bot_to_web_token(db, platform, platform_user_id)
        base = self.settings.app_base_url.rstrip("/")
        link = f"{base}/auth/bind/{token.code}"
        return "\n".join(
            [
                f"🔒 你尚未從 {platform.upper()} 完成登入！",
                "請先開啟以下專屬連結登入或註冊跨平台帳號（10 分鐘內有效）：",
                link,
                "",
                f"若你已在網頁版登入，也可直接輸入：`/bind <網頁產生的綁定碼>`",
                "登入完成後，同一個帳號可同時在 LINE、Slack 共用所有團體與對話記憶。",
            ]
        )

    async def handle_message(
        self,
        db: Session,
        platform: str,
        platform_user_id: str,
        raw_text: str,
        platform_display_name: str | None = None,
        public: bool = False,
    ) -> str:
        if public:
            parts = raw_text.strip().split(maxsplit=1)
            if not parts or parts[0].lower() not in PUBLIC_COMMANDS:
                return "私人指令請使用私訊。"
            if not auth_service.get_user_by_platform(db, platform, platform_user_id):
                return "請先私訊 Bot 完成登入。"
            return await narrate(self.engine, parts[0].lower(), parts[1] if len(parts) == 2 else "")
        text = raw_text.strip()
        if not text:
            return "請輸入指令，輸入 `/help` 查看使用說明。"

        # Normalize leading slash / command
        first_line_match = re.match(r"^(/[^\s]+)(?:\s+([\s\S]*))?$", text)
        if not first_line_match:
            user = auth_service.get_user_by_platform(db, platform, platform_user_id)
            if not user:
                return self._login_prompt(db, platform, platform_user_id)
            return "想傳話請用 /relay 內容，解讀單句請用 /explain 內容。輸入 /help 查看所有指令。"

        cmd = first_line_match.group(1).lower()
        rest = (first_line_match.group(2) or "").strip()

        # Commands allowed BEFORE login
        if cmd in ("/help", "/start"):
            user = auth_service.get_user_by_platform(db, platform, platform_user_id)
            return build_help_text(is_logged_in=user is not None)

        if cmd == "/login":
            user = auth_service.get_user_by_platform(db, platform, platform_user_id)
            if user:
                base = self.settings.app_base_url.rstrip("/")
                return (
                    f"✅ 你目前已登入帳號：{user.display_name}（@{user.username}）。\n"
                    f"若要綁定其他平台或管理團體，可前往：{base}/auth\n"
                    "若要切換帳號，請先輸入 `/logout`。"
                )
            return self._login_prompt(db, platform, platform_user_id)

        if cmd == "/bind":
            if not rest:
                return "用法：`/bind <8碼綁定碼>`（請先至網頁入口登入後產生綁定碼）。"
            try:
                user = auth_service.consume_web_to_bot_token(
                    db,
                    code=rest.split()[0],
                    platform=platform,
                    platform_user_id=platform_user_id,
                    platform_display_name=platform_display_name,
                )
            except ValueError as exc:
                return f"❌ {exc}"
            return (
                f"✅ 綁定成功！已將此 {platform.upper()} 身份連結至帳號 {user.display_name}（@{user.username}）。\n"
                "用 /pair invite 配對傳話，或輸入 `/group list` 查看團體，或 `/group create 公司群 workplace` 建立第一個團體！"
            )

        # Gate all remaining commands behind unified login
        user = auth_service.get_user_by_platform(db, platform, platform_user_id)
        if not user:
            return self._login_prompt(db, platform, platform_user_id)

        if cmd == "/logout":
            auth_service.unlink_platform_identity(db, platform, platform_user_id)
            return f"👋 已解除此 {platform.upper()} 裝置的登入狀態。下次使用前請重新輸入 `/login`。"

        if cmd in {"/pair", "/unpair", "/relay", "/send", "/cancel"}:
            return await handle_relay(db, self.engine, user, platform, platform_user_id, cmd, rest, self.deliver)

        if cmd in PUBLIC_COMMANDS:
            return await narrate(self.engine, cmd, rest)

        if cmd == "/rewrite":
            style, content = parse_style(rest, self.engine)
            try:
                return await self.engine.rewrite(content, style)
            except Exception:
                return "改寫未完成。用法：/rewrite [--polite] 訊息（最多 1500 字）"

        if cmd == "/whoami":
            return self._handle_whoami(db, user)

        if cmd == "/group":
            return self._handle_group(db, user, rest)

        if cmd in ("/message", "/msg"):
            return await self._handle_analyze_message(db, user, rest)

        if cmd == "/me":
            return self._handle_record_me(db, user, rest)

        if cmd == "/targets":
            return self._handle_targets(db, user)

        if cmd == "/history":
            return self._handle_history(db, user, rest)

        if cmd == "/clear":
            return self._handle_clear(db, user, rest)

        return f"未知指令 `{cmd}`，請輸入 `/help` 查看支援的指令。"

    def _require_active_group(self, db: Session, user: User) -> tuple[Group | None, str | None]:
        group = group_service.get_active_group(db, user)
        if not group:
            return None, (
                "⚠️ 你目前尚未選擇任何團體！\n"
                "請先開一個新團體或加入既有團體：\n"
                "• 開新團體：`/group create 公司群 workplace`\n"
                "• 加入團體：`/group join <團體ID>`\n"
                "• 查看團體：`/group list`"
            )
        return group, None

    def _handle_whoami(self, db: Session, user: User) -> str:
        identities = auth_service.list_user_identities(db, user.id)
        platforms_str = "、".join(
            f"{item.platform.upper()}({item.platform_user_id[:10]}…)"
            if len(item.platform_user_id) > 10
            else f"{item.platform.upper()}({item.platform_user_id})"
            for item in identities
        )
        active_group = group_service.get_active_group(db, user)
        group_str = (
            f"{active_group.name} [{active_group.id}]（預設模式：{active_group.default_mode}）"
            if active_group
            else "尚未選擇（可用 `/group create` 或 `/group join`）"
        )
        return "\n".join(
            [
                f"👤 帳號：{user.display_name}（@{user.username}）",
                f"🔗 已綁定平台：{platforms_str or '無'}",
                f"🏷️ 目前團體：{group_str}",
            ]
        )

    def _handle_group(self, db: Session, user: User, rest: str) -> str:
        parts = rest.split()
        if not parts:
            return (
                "團體指令用法：\n"
                "• `/group create <名稱> [模式]`\n"
                "• `/group join <團體ID>`\n"
                "• `/group use <團體ID或名稱>`\n"
                "• `/group list`\n"
                "• `/group mode <模式>`\n"
                "• `/group members`"
            )

        sub = parts[0].lower()
        args = parts[1:]

        if sub == "list":
            groups = group_service.list_user_groups(db, user)
            if not groups:
                return "你目前尚未加入任何團體。試試 `/group create 公司群 workplace` 建立第一個團體！"
            lines = ["🏷️ 你所屬的團體清單："]
            for g in groups:
                mark = "★ " if g.is_active else "• "
                lines.append(
                    f"{mark}{g.name}  |  ID: `{g.id}`  |  模式: {g.default_mode}  |  成員: {g.member_count} 人"
                )
            lines.append("\n切換團體：`/group use <團體ID或名稱>`")
            return "\n".join(lines)

        if sub == "create":
            if not args:
                return "用法：`/group create <團體名稱> [模式]`\n範例：`/group create 公司群 workplace`"
            mode: AnalysisMode = "auto"
            if len(args) >= 2 and args[-1].lower() in MODES:
                mode = args[-1].lower()
                name = " ".join(args[:-1])
            else:
                name = " ".join(args)
            try:
                group = group_service.create_group(db, user, name=name, default_mode=mode)
            except ValueError as exc:
                return f"❌ {exc}"
            return "\n".join(
                [
                    f"✅ 已建立新團體並自動切換至此團體！",
                    f"• 團體名稱：{group.name}",
                    f"• 團體 ID：`{group.id}`（可分享給成員使用 `/group join {group.id}` 加入）",
                    f"• 預設模式：{group.default_mode}",
                    "",
                    "現在可以直接傳送：`/message 王主管 這案子明天開會前我不想看到意外`",
                ]
            )

        if sub == "join":
            if not args:
                return "用法：`/group join <團體ID>`（例如：`/group join grp_1a2b3c4d`）"
            try:
                group, already = group_service.join_group(db, user, args[0])
            except ValueError as exc:
                return f"❌ {exc}"
            prefix = "ℹ️ 你本來就在這個團體內，已為你切換至此團體：" if already else "✅ 成功加入並切換至此團體："
            return f"{prefix}\n• 團體名稱：{group.name}\n• 團體 ID：`{group.id}`\n• 預設模式：{group.default_mode}"

        if sub == "use":
            if not args:
                return "用法：`/group use <團體ID或團體名稱>`"
            try:
                group = group_service.switch_group(db, user, " ".join(args))
            except ValueError as exc:
                return f"❌ {exc}"
            return f"✅ 已切換目前團體為：{group.name} [`{group.id}`]（預設模式：{group.default_mode}）"

        if sub == "mode":
            group, err = self._require_active_group(db, user)
            if err or not group:
                return err or ""
            if not args:
                return f"目前團體「{group.name}」的預設模式為：`{group.default_mode}`。\n修改用法：`/group mode <模式>`"
            if group.owner_user_id != user.id:
                return "只有建立者能調整團體預設情境。"
            try:
                updated = group_service.update_group_mode(db, group, args[0])
            except ValueError as exc:
                return f"❌ {exc}"
            return f"✅ 已將團體「{updated.name}」預設模式更新為：`{updated.default_mode}`"

        if sub == "members":
            group, err = self._require_active_group(db, user)
            if err or not group:
                return err or ""
            members = group_service.list_group_members(db, group.id)
            lines = [f"👥 團體「{group.name}」[`{group.id}`] 成員（共 {len(members)} 人）："]
            for member_user, role in members:
                role_label = "建立者" if role == "owner" else "成員"
                lines.append(f"• {member_user.display_name}（@{member_user.username}）— {role_label}")
            return "\n".join(lines)

        return f"未知的 `/group` 子指令 `{sub}`，請輸入 `/group` 查看用法。"

    async def _handle_analyze_message(self, db: Session, user: User, rest: str) -> str:
        group, err = self._require_active_group(db, user)
        if err or not group:
            return err or ""

        match = re.match(r"^(\S+)\s+([\s\S]+)$", rest)
        if not match:
            return (
                "用法：`/message {姓名} 對話內容`\n"
                "範例：`/message 王主管 這案子老闆很看重喔，你再想想明天怎麼交差`"
            )

        target_name = match.group(1).strip()
        content = match.group(2).strip()
        if len(target_name) > 64:
            return "❌ 對象姓名過長（最多 64 字）。"

        window_size = self.settings.memory_window_size
        prior_turns = memory_service.get_window_turns(
            db, user_id=user.id, group_id=group.id, target_name=target_name, window_size=window_size
        )
        context_prompt = memory_service.format_context_prompt(
            turns=prior_turns,
            group_name=group.name,
            target_name=target_name,
            latest_message=content,
            window_size=window_size,
        )

        requested_mode: AnalysisMode = (
            group.default_mode
            if group.default_mode in MODES
            else "auto"
        )

        try:
            output = await self.engine.analyze(
                context_prompt=context_prompt,
                latest_message=content,
                requested_mode=requested_mode,
                window_turns_used=len(prior_turns),
            )
        except Exception:
            return "❌ 解析未完成，請稍後再試或檢查引擎設定。"

        memory_service.add_turn(
            db,
            group_id=group.id,
            target_name=target_name,
            user_id=user.id,
            speaker="other",
            content=content,
            detected_mode=output.briefing.detected_mode,
            briefing_json=json.dumps(output.briefing.model_dump(), ensure_ascii=False),
        )
        return format_briefing_reply(group=group, target_name=target_name, output=output)

    def _handle_record_me(self, db: Session, user: User, rest: str) -> str:
        group, err = self._require_active_group(db, user)
        if err or not group:
            return err or ""

        match = re.match(r"^(\S+)\s+([\s\S]+)$", rest)
        if not match:
            return "用法：`/me {姓名} 你回覆對方的內容`\n範例：`/me 王主管 收到，方便確認客戶調整的重點嗎？`"

        target_name = match.group(1).strip()
        content = match.group(2).strip()
        if len(target_name) > 64:
            return "❌ 對象姓名過長（最多 64 字）。"
        memory_service.add_turn(
            db,
            group_id=group.id,
            target_name=target_name,
            user_id=user.id,
            speaker="me",
            content=content,
        )
        turns = memory_service.get_window_turns(
            db, user_id=user.id, group_id=group.id, target_name=target_name, window_size=self.settings.memory_window_size
        )
        return (
            f"📝 已將我方回覆存入 [{group.name} · 對象：{target_name}] 的短期記憶"
            f"（目前視窗共 {len(turns)}/{self.settings.memory_window_size} 輪）。"
        )

    def _handle_targets(self, db: Session, user: User) -> str:
        group, err = self._require_active_group(db, user)
        if err or not group:
            return err or ""
        targets = memory_service.list_targets(db, group.id, user.id)
        if not targets:
            return f"團體「{group.name}」目前還沒有任何對象紀錄。\n試試：`/message 王主管 你這份簡報再想想`"
        lines = [f"📇 團體「{group.name}」[`{group.id}`] 對象清單："]
        for t in targets:
            lines.append(f"• {t.target_name}（累計 {t.turn_count} 輪）")
        return "\n".join(lines)

    def _handle_history(self, db: Session, user: User, rest: str) -> str:
        group, err = self._require_active_group(db, user)
        if err or not group:
            return err or ""
        target_name = rest.strip()
        if not target_name:
            return "用法：`/history {姓名}`"
        turns = memory_service.get_window_turns(
            db, user_id=user.id, group_id=group.id, target_name=target_name, window_size=self.settings.memory_window_size
        )
        if not turns:
            return f"團體「{group.name}」內尚無對象「{target_name}」的對話紀錄。"
        lines = [
            f"🧠 [{group.name} · 對象：{target_name}] 滑動視窗紀錄（最近 {len(turns)}/{self.settings.memory_window_size} 輪）："
        ]
        for idx, t in enumerate(turns, start=1):
            role = f"對方({target_name})" if t.speaker == "other" else "我方"
            lines.append(f"{idx}. [{role}] {t.content}")
        return "\n".join(lines)

    def _handle_clear(self, db: Session, user: User, rest: str) -> str:
        group, err = self._require_active_group(db, user)
        if err or not group:
            return err or ""
        target_name = rest.strip()
        if not target_name:
            return "用法：`/clear {姓名}`"
        deleted = memory_service.clear_target(db, group.id, target_name, user.id)
        return f"🧹 已清空 [{group.name} · 對象：{target_name}] 的記憶紀錄（共刪除 {deleted} 筆）。"

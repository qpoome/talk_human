from __future__ import annotations

import json
import re

from sqlalchemy.orm import Session

from ..config import Settings
from ..core.catalog import MODES
from ..core.engine import HybridEngine
from ..models import Group, LocalePreference, User
from ..core.i18n import EN, current_locale, language_of, resolve_locale, tr, using_locale
from ..schemas import AnalysisMode, AnalysisOutput
from .narrator import PUBLIC_COMMANDS, narrate
from .relay_service import Delivery, handle_relay, parse_style
from . import auth_service, group_service, memory_service


def reply_locale(db: Session, platform: str, platform_user_id: str, raw_text: str) -> str:
    parts = raw_text.strip().split(maxsplit=1)
    command = parts[0].lower() if parts else ""
    content = parts[1] if len(parts) > 1 else ""
    preference = db.get(LocalePreference, (platform, platform_user_id))
    # Never infer the language from command names, codes or recipient handles.
    language = current_locale()
    if preference:
        language = preference.locale
    elif command in PUBLIC_COMMANDS | {"/rewrite", "/relay", "/message", "/msg", "/me"}:
        if command in {"/message", "/msg", "/me"} or content.startswith("--"):
            content = content.partition(" ")[2]
        language = language_of(content) if content else current_locale()
    elif command and not command.startswith("/"):
        language = language_of(raw_text)

    return language


def _render_bar(score: int, width: int = 10) -> str:
    filled = max(0, min(width, round(score / 100 * width)))
    return "█" * filled + "░" * (width - filled)


def format_briefing_reply(
    group: Group,
    target_name: str,
    output: AnalysisOutput,
) -> str:
    b = output.briefing
    mode_tag = {"workplace": tr("brief.work"), "dating": tr("brief.dating")}.get(b.detected_mode, b.detected_mode)
    lines: list[str] = [
        tr("brief.title", group.name, target_name, mode_tag),
        tr("brief.meta", output.model_label, output.window_turns_used, output.latency_ms),
    ]
    if output.router:
        lines.append(
            tr("brief.route", output.router.mode, output.router.confidence, output.router.reason)
        )

    lines.extend(
        [
            "",
            tr("brief.literal", b.truth),
            "",
            tr("brief.meaning", b.core_intent),
        ]
    )
    for idx, item in enumerate(b.action_items, start=1):
        lines.append(f"  {idx}. {item}")

    lines.append("")
    lines.append(tr("brief.radar"))
    for r in b.radar:
        note_str = f"（{r.note}）" if r.note else ""
        lines.append(f"• {r.label} {_render_bar(r.score)} {r.score}%{note_str}")

    lines.append("")
    lines.append(tr("brief.replies"))
    for idx, rep in enumerate(b.suggested_replies, start=1):
        lines.append(f"{idx}. 【{rep.style}】\n{rep.text}")

    lines.append("")
    lines.append(tr("brief.remember", target_name))
    return "\n".join(lines)


def build_help_text(is_logged_in: bool) -> str:
    if not is_logged_in:
        return "\n".join(
            [
                tr("help.title"),
                "/lang en · English | /lang zh-TW · 繁體中文 | /lang auto",
                "",
                tr("help.signin"),
                tr("help.login"),
                tr("help.bind"),
                "",
                tr("help.start"),
            ]
        )

    return "\n".join(
        [
            tr("help.commands"),
            "/lang en · English | /lang zh-TW · 繁體中文 | /lang auto",
            "",
            tr("help.relay"),
            tr("help.invite"),
            tr("help.preview"),
            tr("help.cancel"),
            tr("peace.private"),
            tr("help.rewrite"),
            "",
            tr("help.narrator"),
            tr("help.roast"),
            tr("peace.public"),
            "",
            "• /roast --en 最後一場 · /roast --zh one last game",
            tr("help.reading"),
            tr("help.message"),
            tr("help.me"),
            tr("help.targets"),
            tr("help.history"),
            tr("help.clear"),
            "",
            tr("help.groups"),
            tr("group.modes") + ", ".join(MODES),
            tr("help.create"),
            tr("help.join"),
            tr("help.use"),
            tr("help.list"),
            tr("help.mode"),
            tr("help.members"),
            "",
            tr("help.account"),
            tr("help.who"),
            tr("help.manage"),
            tr("help.logout"),
        ]
    )


class BotCommandRouter:
    """Platform-agnostic command handler shared by all bots and the simulator."""

    def __init__(self, settings: Settings, engine: HybridEngine, deliver: Delivery | None = None) -> None:
        self.settings = settings
        self.engine = engine
        self.deliver = deliver

    def _login_prompt(self, db: Session, platform: str, platform_user_id: str) -> str:
        token = auth_service.create_bot_to_web_token(db, platform, platform_user_id)
        base = self.settings.app_base_url.rstrip("/")
        link = f"{base}/auth/bind/{token.code}" + ("?lang=en" if current_locale() == EN else "")
        return "\n".join(
            [
                tr("account.signedOut", platform.upper()),
                tr("account.link"),
                link,
                "/lang en · English | /lang zh-TW · 繁體中文",
                "",
                tr("account.bind"),
                tr("account.sync"),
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
        parts = raw_text.strip().split(maxsplit=1)
        command = parts[0].lower() if parts else ""
        content = parts[1] if len(parts) > 1 else ""
        if command == "/lang" and not public:
            preference = db.get(LocalePreference, (platform, platform_user_id))
            if content.lower() == "auto":
                if preference:
                    db.delete(preference)
                    db.commit()
                return "依訊息自動選擇語言 · Automatic language selection"
            selected = resolve_locale(content)
            if not selected:
                return "語言 · Language\n/lang en · English\n/lang zh-TW · 繁體中文\n/lang auto"
            db.merge(LocalePreference(platform=platform, platform_user_id=platform_user_id, locale=selected))
            db.commit()
            return "English enabled. Try /help." if selected == EN else "已切換至繁體中文。輸入 /help 查看指令。"

        language = reply_locale(db, platform, platform_user_id, raw_text)
        with using_locale(language):
            return await self._dispatch(db, platform, platform_user_id, raw_text, platform_display_name, public)

    async def _dispatch(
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
                return tr("chat.private")
            if not auth_service.get_user_by_platform(db, platform, platform_user_id):
                return tr("chat.login")
            return await narrate(self.engine, parts[0].lower(), parts[1] if len(parts) == 2 else "")
        text = raw_text.strip()
        if not text:
            return tr("chat.empty")

        # Normalize leading slash / command
        first_line_match = re.match(r"^(/[^\s]+)(?:\s+([\s\S]*))?$", text)
        if not first_line_match:
            user = auth_service.get_user_by_platform(db, platform, platform_user_id)
            if not user:
                return self._login_prompt(db, platform, platform_user_id)
            return tr("chat.hint")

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
                    tr("account.signedIn", user.display_name, user.username, base)
                )
            return self._login_prompt(db, platform, platform_user_id)

        if cmd == "/bind":
            if not rest:
                return tr("account.bindUsage")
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
                tr("account.linked", platform.upper(), user.display_name, user.username)
            )

        # Gate all remaining commands behind unified login
        user = auth_service.get_user_by_platform(db, platform, platform_user_id)
        if not user:
            return self._login_prompt(db, platform, platform_user_id)

        if cmd == "/logout":
            auth_service.unlink_platform_identity(db, platform, platform_user_id)
            return tr("account.unlinked", platform.upper())

        if cmd in {"/pair", "/unpair", "/relay", "/send", "/cancel", "/today"}:
            return await handle_relay(db, self.engine, user, platform, platform_user_id, cmd, rest, self.deliver)

        if cmd in PUBLIC_COMMANDS:
            return await narrate(self.engine, cmd, rest)

        if cmd == "/rewrite":
            style, content = parse_style(rest, self.engine)
            try:
                return await self.engine.rewrite(content, style)
            except Exception:
                return tr("chat.rewriteError")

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

        return tr("chat.unknown", cmd)

    def _require_active_group(self, db: Session, user: User) -> tuple[Group | None, str | None]:
        group = group_service.get_active_group(db, user)
        if not group:
            return None, (
                tr("group.required")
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
            tr("group.active", active_group.name, active_group.id, active_group.default_mode)
            if active_group
            else tr("group.unset")
        )
        return "\n".join(
            [
                tr("account.user", user.display_name, user.username),
                tr("account.platforms", platforms_str or tr('account.none')),
                tr("account.group", group_str),
            ]
        )

    def _handle_group(self, db: Session, user: User, rest: str) -> str:
        parts = rest.split()
        if not parts:
            return (
                tr("group.help")
            )

        sub = parts[0].lower()
        args = parts[1:]

        if sub == "list":
            groups = group_service.list_user_groups(db, user)
            if not groups:
                return tr("group.empty")
            lines = [tr("group.list")]
            for g in groups:
                mark = "★ " if g.is_active else "• "
                lines.append(
                    tr("group.item", mark, g.name, g.id, g.default_mode, g.member_count)
                )
            lines.append(tr("group.switch"))
            return "\n".join(lines)

        if sub == "create":
            if not args:
                return tr("group.createUsage")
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
                    tr("group.created"),
                    tr("group.name", group.name),
                    tr("group.id", group.id, group.id),
                    tr("group.default", group.default_mode),
                    "",
                    tr("group.try"),
                ]
            )

        if sub == "join":
            if not args:
                return tr("group.joinUsage")
            try:
                group, already = group_service.join_group(db, user, args[0])
            except ValueError as exc:
                return f"❌ {exc}"
            prefix = tr("group.already") if already else tr("group.joined")
            return tr("group.details", prefix, group.name, group.id, group.default_mode)

        if sub == "use":
            if not args:
                return tr("group.useUsage")
            try:
                group = group_service.switch_group(db, user, " ".join(args))
            except ValueError as exc:
                return f"❌ {exc}"
            return tr("group.switched", group.name, group.id, group.default_mode)

        if sub == "mode":
            group, err = self._require_active_group(db, user)
            if err or not group:
                return err or ""
            if not args:
                return tr("group.mode", group.name, group.default_mode)
            if group.owner_user_id != user.id:
                return tr("group.ownerOnly")
            try:
                updated = group_service.update_group_mode(db, group, args[0])
            except ValueError as exc:
                return f"❌ {exc}"
            return tr("group.updated", updated.name, updated.default_mode)

        if sub == "members":
            group, err = self._require_active_group(db, user)
            if err or not group:
                return err or ""
            members = group_service.list_group_members(db, group.id)
            lines = [tr("group.members", group.name, group.id, len(members))]
            for member_user, role in members:
                role_label = tr("group.owner") if role == "owner" else tr("group.member")
                lines.append(f"• {member_user.display_name}（@{member_user.username}）— {role_label}")
            return "\n".join(lines)

        return tr("group.unknown", sub)

    async def _handle_analyze_message(self, db: Session, user: User, rest: str) -> str:
        group, err = self._require_active_group(db, user)
        if err or not group:
            return err or ""

        match = re.match(r"^(\S+)\s+([\s\S]+)$", rest)
        if not match:
            return (
                tr("chat.usage")
            )

        target_name = match.group(1).strip()
        content = match.group(2).strip()
        if len(target_name) > 64:
            return tr("chat.longName")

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
            return tr("chat.error")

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
            return tr("chat.me")

        target_name = match.group(1).strip()
        content = match.group(2).strip()
        if len(target_name) > 64:
            return tr("chat.longName")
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
            tr("chat.saved", group.name, target_name, len(turns), self.settings.memory_window_size)
        )

    def _handle_targets(self, db: Session, user: User) -> str:
        group, err = self._require_active_group(db, user)
        if err or not group:
            return err or ""
        targets = memory_service.list_targets(db, group.id, user.id)
        if not targets:
            return tr("chat.emptyList", group.name)
        lines = [tr("chat.targets", group.name, group.id)]
        for t in targets:
            lines.append(tr("chat.count", t.target_name, t.turn_count))
        return "\n".join(lines)

    def _handle_history(self, db: Session, user: User, rest: str) -> str:
        group, err = self._require_active_group(db, user)
        if err or not group:
            return err or ""
        target_name = rest.strip()
        if not target_name:
            return tr("chat.history")
        turns = memory_service.get_window_turns(
            db, user_id=user.id, group_id=group.id, target_name=target_name, window_size=self.settings.memory_window_size
        )
        if not turns:
            return tr("chat.noHistory", group.name, target_name)
        lines = [
            tr("chat.recent", group.name, target_name, len(turns), self.settings.memory_window_size)
        ]
        for idx, t in enumerate(turns, start=1):
            role = tr("chat.other", target_name) if t.speaker == "other" else tr("chat.mine")
            lines.append(f"{idx}. [{role}] {t.content}")
        return "\n".join(lines)

    def _handle_clear(self, db: Session, user: User, rest: str) -> str:
        group, err = self._require_active_group(db, user)
        if err or not group:
            return err or ""
        target_name = rest.strip()
        if not target_name:
            return tr("chat.clear")
        deleted = memory_service.clear_target(db, group.id, target_name, user.id)
        return tr("chat.cleared", group.name, target_name, deleted)

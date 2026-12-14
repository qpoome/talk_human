"""Telegram Bot API. Private chats and explicitly invoked group narration only."""
import hmac
import re
from functools import partial
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from sqlalchemy.orm import Session, sessionmaker

from ..config import Settings
from ..services.command_router import BotCommandRouter
from ..services.narrator import public_text
from .incoming import parse_payload, process_message

WEBHOOK_SECRET = re.compile(r"[A-Za-z0-9_-]{1,256}")


async def register_webhook(settings: Settings, url: str) -> bool:
    """Only the saved HTTPS endpoint may be registered by the local admin."""
    token = settings.telegram_bot_token.strip()
    secret = settings.telegram_webhook_secret.strip()
    if url != settings.app_base_url.rstrip("/") + "/webhooks/telegram":
        return False
    try:
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or parsed.query or parsed.fragment or not token or not WEBHOOK_SECRET.fullmatch(secret)):
            return False
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(
                f"https://api.telegram.org/bot{token}/setWebhook",
                json={"url": url, "secret_token": secret, "allowed_updates": ["message"]},
            )
        return response.is_success and response.json().get("ok") is True
    except (httpx.HTTPError, ValueError, AttributeError):
        return False


def telegram_text(text: str, username: str, public: bool) -> str | None:
    parts = text.strip().split(maxsplit=1)
    if not parts:
        return None
    head, content = parts[0], parts[1] if len(parts) > 1 else ""
    username = username.strip().lstrip("@").lower()
    mentioned = False
    if head.startswith("/") and "@" in head:
        command, _, target = head.partition("@")
        if not username or target.lower() != username:
            return None
        text = f"{command} {content}".strip()
    elif public and head.startswith("@"):
        if not username or head[1:].lower() != username:
            return None
        mentioned, text = True, content
    return public_text(text, mentioned) if public else text


async def send_telegram(token: str, chat_id: int, text: str, *, thread: int | None = None) -> bool:
    if not token or not chat_id or not 0 < len(text) <= 4096:
        return False
    payload = {"chat_id": chat_id, "text": text, "link_preview_options": {"is_disabled": True}}
    if thread is not None:
        payload["message_thread_id"] = thread
    async with httpx.AsyncClient(timeout=10.0) as client:
        res = await client.post(f"https://api.telegram.org/bot{token}/sendMessage", json=payload)
    return res.is_success and res.json().get("ok") is True


def create_telegram_router(
    settings: Settings, commands: BotCommandRouter, sessions: sessionmaker[Session],
) -> APIRouter:
    router = APIRouter()

    @router.post("/webhooks/telegram")
    async def webhook(request: Request, tasks: BackgroundTasks):
        token = settings.telegram_bot_token.strip()
        secret = settings.telegram_webhook_secret.strip()
        if not token or not WEBHOOK_SECRET.fullmatch(secret):
            raise HTTPException(status_code=503, detail="Telegram not configured")
        header = request.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not hmac.compare_digest(header.encode(), secret.encode()):
            raise HTTPException(status_code=403, detail="Invalid Telegram secret")
        update = parse_payload(await request.body())
        event_id, message = update.get("update_id"), update.get("message")
        if type(event_id) is not int or event_id < 0 or not isinstance(message, dict):
            return {"ok": True}
        sender, chat, raw = message.get("from"), message.get("chat"), message.get("text")
        if not isinstance(sender, dict) or not isinstance(chat, dict) or not isinstance(raw, str):
            return {"ok": True}
        user_id, chat_id = sender.get("id"), chat.get("id")
        if sender.get("is_bot") or message.get("sender_chat") or type(user_id) is not int or user_id <= 0:
            return {"ok": True}
        public = chat.get("type") in ("group", "supergroup")
        if type(chat_id) is not int:
            return {"ok": True}
        private = chat.get("type") == "private" and chat_id == user_id
        if not private and not (public and chat_id < 0):
            return {"ok": True}
        text = telegram_text(raw, settings.telegram_bot_username, public)
        if text:
            thread = message.get("message_thread_id") if public else None
            tasks.add_task(
                process_message, commands, sessions, platform="telegram", scope=token.partition(":")[0],
                event_id=str(event_id), address=str(user_id), text=text, public=public, limit=4096,
                reply=partial(send_telegram, token, chat_id, thread=thread if type(thread) is int else None),
            )
        return {"ok": True}

    return router

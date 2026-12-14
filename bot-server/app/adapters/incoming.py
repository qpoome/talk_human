"""Authenticated, one-shot text events for Telegram and Messenger."""
import json
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session, sessionmaker

from ..services.command_router import BotCommandRouter
from ..services.webhook_service import claim_event, messenger_can_reply

logger = logging.getLogger(__name__)


def omit_credential_urls(record: logging.LogRecord) -> bool:
    """Telegram embeds tokens in the path. Meta sends a verify token in the query."""
    message = record.getMessage()
    return "api.telegram.org/bot" not in message and "/webhooks/messenger?" not in message


def parse_payload(body: bytes) -> dict:
    try:
        payload = json.loads(body)
    except (ValueError, RecursionError):
        payload = None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Invalid webhook payload")
    return payload


async def process_message(
    router: BotCommandRouter, sessions: sessionmaker[Session], *,
    platform: str, scope: str, event_id: str, address: str, text: str,
    reply: Callable[[str], Awaitable[bool]], limit: int,
    public: bool = False, sent_at: datetime | None = None,
) -> None:
    # A separate session per event lets the webhook acknowledge before inference.
    try:
        with sessions() as db:
            if not claim_event(db, platform, scope, event_id, address, sent_at):
                return
            response = await router.handle_message(
                db=db, platform=platform, platform_user_id=address, raw_text=text, public=public,
            )
            if platform == "messenger" and not messenger_can_reply(db, address):
                return
        # Only split the bot's own replies. Confirmed relay text is always one message.
        for start in range(0, len(response), limit):
            if not await reply(response[start:start + limit]):
                logger.warning("%s reply failed", platform)
                break
    except Exception as exc:
        # Exceptions may contain message text, SQL parameters or a token-bearing URL.
        logger.error("%s event failed (%s)", platform, type(exc).__name__)

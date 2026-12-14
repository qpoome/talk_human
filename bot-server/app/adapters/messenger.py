"""Facebook Messenger Page webhooks and the standard messaging window."""
import hashlib
import hmac
import re
from datetime import datetime, timezone
from functools import partial

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session, sessionmaker

from ..config import Settings
from ..services.command_router import BotCommandRouter
from .incoming import parse_payload, process_message


def _valid_id(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[1-9][0-9]{0,31}", value) is not None


def _items(items: object):
    if isinstance(items, list):
        yield from (item for item in items if isinstance(item, dict))


async def send_messenger(
    settings: Settings, address: str, text: str, *, relay: bool = False,
) -> bool:
    page, _, psid = address.partition(":")
    token = settings.messenger_page_access_token.strip()
    if not token or not _valid_id(psid) or not _valid_id(page) or page != settings.messenger_page_id.strip():
        return False
    if not 0 < len(text) <= 2000:
        return False
    async with httpx.AsyncClient(timeout=10.0) as client:
        res = await client.post(
            f"https://graph.facebook.com/v27.0/{page}/messages",
            headers={"Authorization": f"Bearer {token}"},
            json={"recipient": {"id": psid}, "messaging_type": "UPDATE" if relay else "RESPONSE",
                  "message": {"text": text}},
        )
    return res.is_success and bool(res.json().get("message_id"))


def create_messenger_router(
    settings: Settings, commands: BotCommandRouter, sessions: sessionmaker[Session],
) -> APIRouter:
    router = APIRouter()

    @router.get("/webhooks/messenger", response_class=PlainTextResponse)
    def verify(request: Request):
        query = request.query_params
        token = settings.messenger_verify_token.strip()
        if not token:
            raise HTTPException(status_code=503, detail="Messenger verification not configured")
        if (query.get("hub.mode") != "subscribe" or not query.get("hub.challenge")
                or not hmac.compare_digest(query.get("hub.verify_token", "").encode(), token.encode())):
            raise HTTPException(status_code=403, detail="Invalid verification request")
        return query["hub.challenge"]

    @router.post("/webhooks/messenger", response_class=PlainTextResponse)
    async def webhook(request: Request, tasks: BackgroundTasks):
        secret = settings.messenger_app_secret.strip()
        page = settings.messenger_page_id.strip()
        if not secret or not _valid_id(page) or not settings.messenger_page_access_token.strip():
            raise HTTPException(status_code=503, detail="Messenger not configured")
        body = await request.body()
        expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        signature = request.headers.get("X-Hub-Signature-256", "")
        if not hmac.compare_digest(signature.encode(), expected.encode()):
            raise HTTPException(status_code=403, detail="Invalid Messenger signature")
        payload = parse_payload(body)
        if payload.get("object") != "page":
            return "EVENT_RECEIVED"
        for entry in _items(payload.get("entry")):
            if entry.get("id") != page:
                continue
            for event in _items(entry.get("messaging")):
                msg, sender, recipient = event.get("message"), event.get("sender"), event.get("recipient")
                if not isinstance(msg, dict) or msg.get("is_echo") or msg.get("is_deleted"):
                    continue
                if not isinstance(recipient, dict) or recipient.get("id") != page:
                    continue
                psid = sender.get("id") if isinstance(sender, dict) else None
                if not _valid_id(psid) or psid == page:
                    continue
                mid, text, timestamp = msg.get("mid"), msg.get("text"), event.get("timestamp")
                if not isinstance(mid, str) or not mid or not isinstance(text, str) or not text.strip():
                    continue
                if type(timestamp) is not int or not 0 < timestamp < 10**14:
                    continue
                # A PSID identifies the person only in the context of this Page.
                address = f"{page}:{psid}"
                tasks.add_task(
                    process_message, commands, sessions, platform="messenger", scope=page,
                    event_id=mid, address=address, text=text, limit=2000,
                    sent_at=datetime.fromtimestamp(timestamp / 1000, timezone.utc),
                    reply=partial(send_messenger, settings, address),
                )
        return "EVENT_RECEIVED"

    return router

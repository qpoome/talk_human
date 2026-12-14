from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import time
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session, sessionmaker

from ..core.i18n import tr, using_locale
from ..config import Settings
from ..core.security import (
    sign_session_cookie,
    verify_oauth_state,
    verify_session_cookie,
)
from ..services import auth_service
from ..services.narrator import LOCAL_COMMANDS, PUBLIC_COMMANDS, public_text
from ..services.command_router import BotCommandRouter, reply_locale
from ..web.portal import SESSION_COOKIE

logger = logging.getLogger(__name__)

SLACK_MENTION_RE = re.compile(r"^<@[A-Z0-9]+>\s*")
ALLOWED_SLACK_RESPONSE_HOSTS = {"hooks.slack.com", "hooks.slack-gov.com"}


def _is_https_request(request: Request) -> bool:
    return (
        request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower() == "https"
    )


def is_valid_slack_response_url(url: str) -> bool:
    """Validate Slack response_url to prevent SSRF before posting async replies."""
    clean = (url or "").strip()
    if not clean:
        return False
    parsed = urlparse(clean)
    return parsed.scheme == "https" and (parsed.hostname or "").lower() in ALLOWED_SLACK_RESPONSE_HOSTS


def _is_slow_ai_command(text: str) -> bool:
    commands = (PUBLIC_COMMANDS - LOCAL_COMMANDS) | {"/message", "/msg", "/relay", "/rewrite", "/send"}
    lower = text.strip().lower()
    return bool(lower) and lower.split()[0] in commands


def verify_slack_signature(
    body: bytes,
    timestamp: str | None,
    signature: str | None,
    signing_secret: str,
) -> bool:
    if not signing_secret or not timestamp or not signature:
        return False
    try:
        ts = int(timestamp)
    except ValueError:
        return False
    if abs(int(time.time()) - ts) > 300:
        return False

    basestring = f"v0:{timestamp}:{body.decode('utf-8', errors='replace')}".encode("utf-8")
    digest = hmac.new(signing_secret.encode("utf-8"), basestring, hashlib.sha256).hexdigest()
    expected = f"v0={digest}"
    return hmac.compare_digest(expected, signature)


async def send_slack_message(channel: str, text: str, bot_token: str) -> bool:
    if not channel:
        return False
    if not bot_token.strip():
        logger.warning("SLACK_BOT_TOKEN is not configured; skipping Slack chat.postMessage.")
        return False
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                "https://slack.com/api/chat.postMessage",
                headers={
                    "Content-Type": "application/json; charset=utf-8",
                    "Authorization": f"Bearer {bot_token.strip()}",
                },
                json={"channel": channel, "text": text, "mrkdwn": False, "unfurl_links": False, "unfurl_media": False},
            )
    except httpx.HTTPError as exc:
        logger.error("Failed to call Slack chat.postMessage: %s", exc)
        return False

    if resp.status_code >= 400:
        logger.error("Slack chat.postMessage HTTP %s: %s", resp.status_code, resp.text[:300])
        return False
    try:
        body = resp.json()
        if not body.get("ok"):
            logger.error("Slack chat.postMessage error: %s", body.get("error", body))
            return False
    except ValueError:
        logger.error("Slack chat.postMessage returned non-JSON body: %s", resp.text[:200])
        return False
    return True


async def send_slack_response_url(
    response_url: str,
    text: str,
    replace_original: bool = True,
) -> bool:
    if not is_valid_slack_response_url(response_url):
        logger.warning("Refused to post to untrusted Slack response_url: %s", response_url[:120])
        return False
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                response_url,
                headers={"Content-Type": "application/json; charset=utf-8"},
                json={
                    "response_type": "ephemeral",
                    "replace_original": replace_original,
                    "text": text,
                },
            )
    except httpx.HTTPError as exc:
        logger.error("Failed to post async reply to Slack response_url: %s", exc)
        return False

    if resp.status_code >= 400:
        logger.error("Slack response_url returned HTTP %s: %s", resp.status_code, resp.text[:300])
        return False
    return True


def create_slack_router(
    settings: Settings,
    command_router: BotCommandRouter,
    get_db,
    session_factory: sessionmaker[Session] | None = None,
) -> APIRouter:
    router = APIRouter(tags=["slack"])

    async def _run_slash_async(
        user_id: str,
        user_name: str | None,
        full_text: str,
        response_url: str,
    ) -> None:
        if session_factory is None:
            return
        try:
            with session_factory() as bg_db:
                reply_text = await command_router.handle_message(
                    db=bg_db,
                    platform="slack",
                    platform_user_id=user_id,
                    raw_text=full_text,
                    platform_display_name=user_name,
                )
        except Exception:
            logger.exception("Unhandled error in async Slack slash command for user %s", user_id)
            reply_text = tr("error.parse")
        await send_slack_response_url(response_url, reply_text, replace_original=True)

    async def _run_event_async(
        slack_user_id: str,
        channel: str,
        raw_text: str,
    ) -> None:
        if session_factory is None:
            return
        try:
            with session_factory() as bg_db:
                reply_text = await command_router.handle_message(
                    db=bg_db,
                    platform="slack",
                    platform_user_id=slack_user_id,
                    raw_text=raw_text,
                    public=not channel.startswith("D"),
                )
        except Exception:
            logger.exception("Unhandled error in async Slack event for user %s", slack_user_id)
            reply_text = tr("error.chat")
        await send_slack_message(channel, reply_text, settings.slack_bot_token)

    def _require_valid_slack_signature(
        raw_body: bytes,
        timestamp: str | None,
        signature: str | None,
    ) -> None:
        signing_secret = settings.slack_signing_secret.strip()
        if not signing_secret:
            logger.warning("Rejected Slack webhook: SLACK_SIGNING_SECRET is not configured.")
            raise HTTPException(status_code=503, detail="Slack signing secret is not configured")
        if not verify_slack_signature(raw_body, timestamp, signature, signing_secret):
            raise HTTPException(status_code=401, detail="Invalid Slack signature")

    @router.post("/webhooks/slack/events")
    async def slack_events(
        request: Request,
        background_tasks: BackgroundTasks,
        x_slack_request_timestamp: str | None = Header(default=None),
        x_slack_signature: str | None = Header(default=None),
        x_slack_retry_num: str | None = Header(default=None),
        db: Session = Depends(get_db),
    ) -> dict[str, object]:
        raw_body = await request.body()
        _require_valid_slack_signature(raw_body, x_slack_request_timestamp, x_slack_signature)

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON payload") from exc

        # Slack Events API URL verification handshake
        if payload.get("type") == "url_verification":
            return {"challenge": payload.get("challenge", "")}

        # Ignore Slack automatic retries to avoid duplicate AI inference and DB turns
        if x_slack_retry_num is not None:
            logger.info("Ignoring Slack event retry #%s", x_slack_retry_num)
            return {"ok": True, "ignored": "retry"}

        if payload.get("type") != "event_callback":
            return {"ok": True}

        event = payload.get("event") or {}
        if event.get("bot_id") or event.get("subtype"):
            return {"ok": True}

        event_type = event.get("type")
        if event_type not in ("message", "app_mention"):
            return {"ok": True}

        slack_user_id = str(event.get("user") or "")
        channel = str(event.get("channel") or "")
        raw_text = SLACK_MENTION_RE.sub("", str(event.get("text") or "")).strip()
        if not slack_user_id or not raw_text:
            return {"ok": True}

        public = not channel.startswith("D")
        if public:
            invoked = public_text(raw_text, mentioned=True) if event_type == "app_mention" else None
            if not invoked:
                return {"ok": True}
            raw_text = invoked

        # Avoid Slack's 3-second Events API timeout on LLM calls when bot token is configured
        if (
            _is_slow_ai_command(raw_text)
            and settings.slack_bot_token.strip()
            and session_factory is not None
        ):
            background_tasks.add_task(_run_event_async, slack_user_id, channel, raw_text)
            return {"ok": True, "queued": True}

        try:
            reply_text = await command_router.handle_message(
                db=db,
                platform="slack",
                platform_user_id=slack_user_id,
                raw_text=raw_text,
                public=public,
            )
        except Exception:
            logger.exception("Unhandled error while processing Slack event for user %s", slack_user_id)
            reply_text = tr("error.chat")
        await send_slack_message(channel, reply_text, settings.slack_bot_token)
        return {"ok": True, "reply": reply_text}

    @router.post("/webhooks/slack/commands")
    async def slack_slash_command(
        request: Request,
        background_tasks: BackgroundTasks,
        x_slack_request_timestamp: str | None = Header(default=None),
        x_slack_signature: str | None = Header(default=None),
        db: Session = Depends(get_db),
    ) -> dict[str, str]:
        raw_body = await request.body()
        _require_valid_slack_signature(raw_body, x_slack_request_timestamp, x_slack_signature)

        form = parse_qs(raw_body.decode("utf-8", errors="replace"), keep_blank_values=True)
        command = (form.get("command") or [""])[0].strip()
        text = (form.get("text") or [""])[0].strip()
        user_id = (form.get("user_id") or [""])[0].strip()
        user_name = (form.get("user_name") or [""])[0].strip()
        response_url = (form.get("response_url") or [""])[0].strip()
        if not command or not user_id:
            raise HTTPException(status_code=400, detail="Missing Slack command or user_id")

        full_text = f"{command} {text}".strip()

        # Ack within Slack's 3-second window and push full AI briefing asynchronously via response_url
        if _is_slow_ai_command(full_text) and response_url and session_factory is not None:
            if is_valid_slack_response_url(response_url):
                background_tasks.add_task(
                    _run_slash_async,
                    user_id,
                    user_name or None,
                    full_text,
                    response_url,
                )
                with using_locale(reply_locale(db, "slack", user_id, full_text)):
                    return {"response_type": "ephemeral", "text": tr("error.wait")}
            logger.warning("Ignored untrusted Slack response_url in slash command: %s", response_url[:120])

        try:
            reply_text = await command_router.handle_message(
                db=db,
                platform="slack",
                platform_user_id=user_id,
                raw_text=full_text,
                platform_display_name=user_name or None,
            )
        except Exception:
            logger.exception("Unhandled error in Slack slash command for user %s", user_id)
            reply_text = tr("error.command")
        # Ephemeral response keeps personal subtext briefings private to the caller
        return {"response_type": "ephemeral", "text": reply_text}

    @router.get("/auth/oauth/slack/callback")
    async def slack_oauth_callback(
        request: Request,
        code: str = "",
        state: str = "",
        db: Session = Depends(get_db),
    ) -> RedirectResponse:
        state_data = verify_oauth_state(state, settings.secret_key)
        if not state_data or not code:
            return RedirectResponse(
                url=f"/auth?{urlencode({'err': tr('web.slackExpired')})}",
                status_code=303,
            )

        if not settings.slack_client_id.strip() or not settings.slack_client_secret.strip():
            logger.warning("Slack OAuth callback invoked without Slack OAuth credentials configured.")
            return RedirectResponse(
                url=f"/auth?{urlencode({'err': tr('web.slackSetup')})}",
                status_code=303,
            )

        redirect_uri = f"{settings.app_base_url.rstrip('/')}/auth/oauth/slack/callback"
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                token_resp = await client.post(
                    "https://slack.com/api/oauth.v2.access",
                    data={
                        "client_id": settings.slack_client_id,
                        "client_secret": settings.slack_client_secret,
                        "code": code,
                        "redirect_uri": redirect_uri,
                    },
                )
                resp_json = token_resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.error("Slack OAuth token exchange failed: %s", exc)
            return RedirectResponse(
                url=f"/auth?{urlencode({'err': tr('web.slackConnect')})}",
                status_code=303,
            )

        if not resp_json.get("ok"):
            logger.error("Slack OAuth rejected: %s", resp_json.get("error", resp_json))
            return RedirectResponse(
                url=f"/auth?{urlencode({'err': tr('web.slackToken')})}",
                status_code=303,
            )

        authed = resp_json.get("authed_user") or {}
        slack_uid = str(authed.get("id") or "")
        if not slack_uid:
            return RedirectResponse(
                url=f"/auth?{urlencode({'err': tr('web.slackMissing')})}", status_code=303
            )

        existing_uid = verify_session_cookie(request.cookies.get(SESSION_COOKIE), settings.secret_key)
        user = auth_service.get_user_by_id(db, existing_uid) if existing_uid else None
        if user:
            auth_service.link_platform_identity(db, user, "slack", slack_uid)
        else:
            user = auth_service.find_or_create_oauth_user(db, "slack", slack_uid, f"Slack-{slack_uid[:6]}")

        bind_code = state_data.get("bind_code", "").strip()
        if bind_code:
            try:
                auth_service.consume_bot_to_web_token(db, bind_code, user)
            except ValueError:
                pass

        resp = RedirectResponse(
            url=f"/auth?{urlencode({'msg': tr('web.slackLinked')})}",
            status_code=303,
        )
        resp.set_cookie(
            SESSION_COOKIE,
            sign_session_cookie(user.id, settings.secret_key),
            httponly=True,
            secure=_is_https_request(request),
            samesite="lax",
            max_age=86400 * 7,
        )
        return resp

    return router

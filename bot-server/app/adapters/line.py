from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from ..config import Settings
from ..core.security import (
    sign_session_cookie,
    verify_oauth_state,
    verify_session_cookie,
)
from ..services import auth_service
from ..services.narrator import public_text
from ..services.command_router import BotCommandRouter
from ..web.portal import SESSION_COOKIE

logger = logging.getLogger(__name__)


def _is_https_request(request: Request) -> bool:
    return (
        request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower() == "https"
    )


def verify_line_signature(body: bytes, signature: str | None, channel_secret: str) -> bool:
    if not channel_secret or not signature:
        return False
    digest = hmac.new(channel_secret.encode("utf-8"), body, hashlib.sha256).digest()
    expected = base64.b64encode(digest).decode("ascii")
    return hmac.compare_digest(expected, signature)


async def send_line_reply(reply_token: str, text: str, access_token: str) -> bool:
    if not reply_token:
        return False
    if not access_token.strip():
        logger.warning("LINE_CHANNEL_ACCESS_TOKEN is not configured; skipping LINE reply push.")
        return False
    # LINE text message max length is 5000 chars
    safe_text = text[:4900]
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                "https://api.line.me/v2/bot/message/reply",
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {access_token.strip()}",
                },
                json={
                    "replyToken": reply_token,
                    "messages": [{"type": "text", "text": safe_text}],
                },
            )
    except httpx.HTTPError as exc:
        logger.error("Failed to send LINE reply due to network error: %s", exc)
        return False

    if resp.status_code >= 400:
        logger.error(
            "LINE reply API returned HTTP %s: %s",
            resp.status_code,
            resp.text[:300],
        )
        return False
    return True


def create_line_router(
    settings: Settings,
    command_router: BotCommandRouter,
    get_db,
) -> APIRouter:
    router = APIRouter(tags=["line"])

    @router.post("/webhooks/line")
    async def line_webhook(
        request: Request,
        x_line_signature: str | None = Header(default=None),
        db: Session = Depends(get_db),
    ) -> dict[str, object]:
        raw_body = await request.body()
        channel_secret = settings.line_channel_secret.strip()
        if not channel_secret:
            logger.warning("Rejected LINE webhook: LINE_CHANNEL_SECRET is not configured.")
            raise HTTPException(status_code=503, detail="LINE channel secret is not configured")
        if not verify_line_signature(raw_body, x_line_signature, channel_secret):
            raise HTTPException(status_code=401, detail="Invalid LINE signature")

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON payload") from exc

        events = payload.get("events", [])
        replies: list[dict[str, str]] = []

        for event in events:
            if event.get("type") != "message":
                continue
            message = event.get("message") or {}
            if message.get("type") != "text":
                continue
            source = event.get("source") or {}
            public = source.get("type") != "user"
            text = str(message.get("text") or "")
            if public:
                invoked = public_text(text)
                if not invoked:
                    continue
                text = invoked
            line_user_id = source.get("userId")
            if not line_user_id:
                continue

            try:
                reply_text = await command_router.handle_message(
                    db=db,
                    platform="line",
                    platform_user_id=str(line_user_id),
                    raw_text=text,
                    public=public,
                )
            except Exception:
                logger.exception("Unhandled error while processing LINE message for user %s", line_user_id)
                reply_text = "⚠️ 系統處理訊息時發生暫時性錯誤，請稍後再試。"

            reply_token = str(event.get("replyToken") or "")
            await send_line_reply(reply_token, reply_text, settings.line_channel_access_token)
            replies.append({"userId": str(line_user_id), "reply": reply_text})

        return {"status": "ok", "handled": len(replies)}

    @router.get("/auth/oauth/line/callback")
    async def line_oauth_callback(
        request: Request,
        code: str = "",
        state: str = "",
        db: Session = Depends(get_db),
    ) -> RedirectResponse:
        state_data = verify_oauth_state(state, settings.secret_key)
        if not state_data or not code:
            return RedirectResponse(
                url=f"/auth?{urlencode({'err': 'LINE Login 授權驗證失敗或已逾時'})}",
                status_code=303,
            )

        if not settings.line_login_channel_id.strip() or not settings.line_login_channel_secret.strip():
            logger.warning("LINE Login callback invoked without LINE Login credentials configured.")
            return RedirectResponse(
                url=f"/auth?{urlencode({'err': '系統尚未完成 LINE Login 設定'})}",
                status_code=303,
            )

        redirect_uri = f"{settings.app_base_url.rstrip('/')}/auth/oauth/line/callback"
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                token_resp = await client.post(
                    "https://api.line.me/oauth2/v2.1/token",
                    data={
                        "grant_type": "authorization_code",
                        "code": code,
                        "redirect_uri": redirect_uri,
                        "client_id": settings.line_login_channel_id,
                        "client_secret": settings.line_login_channel_secret,
                    },
                )
                if token_resp.status_code != 200:
                    logger.error("LINE OAuth token exchange failed (%s): %s", token_resp.status_code, token_resp.text[:300])
                    return RedirectResponse(
                        url=f"/auth?{urlencode({'err': 'LINE Token 交換失敗，請檢查 LINE Login 設定'})}",
                        status_code=303,
                    )
                access_token = token_resp.json().get("access_token", "")
                profile_resp = await client.get(
                    "https://api.line.me/v2/profile",
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                if profile_resp.status_code != 200:
                    logger.error("LINE OAuth profile fetch failed (%s): %s", profile_resp.status_code, profile_resp.text[:300])
                    return RedirectResponse(
                        url=f"/auth?{urlencode({'err': '無法讀取 LINE 使用者資料'})}",
                        status_code=303,
                    )
                profile = profile_resp.json()
        except httpx.HTTPError as exc:
            logger.error("LINE OAuth network error: %s", exc)
            return RedirectResponse(
                url=f"/auth?{urlencode({'err': '連線 LINE 授權伺服器失敗，請稍後再試'})}",
                status_code=303,
            )

        line_uid = str(profile.get("userId") or "")
        display_name = str(profile.get("displayName") or "LINE User")
        if not line_uid:
            return RedirectResponse(
                url=f"/auth?{urlencode({'err': 'LINE 回傳資料缺少 userId'})}", status_code=303
            )

        # If user is already logged in on web, link LINE to that unified account; else find/create
        existing_uid = verify_session_cookie(request.cookies.get(SESSION_COOKIE), settings.secret_key)
        user = auth_service.get_user_by_id(db, existing_uid) if existing_uid else None
        if user:
            auth_service.link_platform_identity(db, user, "line", line_uid, display_name)
        else:
            user = auth_service.find_or_create_oauth_user(db, "line", line_uid, display_name)

        # If initiated from another platform's /login link (bind_code), consume that token too
        bind_code = state_data.get("bind_code", "").strip()
        if bind_code:
            try:
                auth_service.consume_bot_to_web_token(db, bind_code, user, display_name)
            except ValueError:
                pass

        resp = RedirectResponse(
            url=f"/auth?{urlencode({'msg': f'LINE Login 登入成功（{display_name}）！'})}",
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

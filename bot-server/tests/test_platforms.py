"""Exercise both transports through FastAPI without contacting Facebook or Telegram."""
import asyncio
import hashlib
import hmac
import json
import logging
import re
from datetime import timedelta
from itertools import count

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.adapters.delivery import PrivateDelivery
from app.config import Settings
from app.factory import create_app
from app.models import LoginToken, SystemSetting, WebhookReceipt, utcnow
from app.services import auth_service

TG = "/webhooks/telegram"
FB = "/webhooks/messenger"
TG_HEADERS = {"X-Telegram-Bot-Api-Secret-Token": "local_test-secret"}
SIGNING_KEY = "test-messenger-app-secret"


@pytest.fixture
def bots(tmp_path, monkeypatch):
    settings = Settings(
        _env_file=None, database_url=f"sqlite:///{tmp_path.as_posix()}/bots.db",
        secret_key="x" * 32, admin_password="local-test-only", ai_provider="demo",
        app_base_url="https://bot.example", enable_simulator=True,
        telegram_bot_token="1234:local-bot", telegram_bot_username="TalkHumanBot",
        telegram_webhook_secret="local_test-secret", messenger_page_id="800",
        messenger_page_access_token="local-page-token", messenger_app_secret=SIGNING_KEY,
        messenger_verify_token="verify-me",
    )
    calls = []

    async def post(self, url, **kwargs):
        calls.append((url, kwargs))
        if url.startswith("https://api.telegram.org/"):
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(200, json={"message_id": "ack"})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    app = create_app(settings)
    with TestClient(app, client=("127.0.0.1", 8000)) as client:
        yield client, calls


def telegram(text, event_id=1, **kwargs):
    return {"update_id": event_id, "message": {
        "from": {"id": 101, "is_bot": False}, "chat": {"id": 101, "type": "private"},
        "text": text, **kwargs,
    }}


def messenger(text, mid="m1", **kwargs):
    return {
        "timestamp": int(utcnow().timestamp() * 1000), "sender": {"id": "202"},
        "recipient": {"id": "800"}, "message": {"text": text, "mid": mid}, **kwargs,
    }


def send_fb(client, *events, page="800"):
    body = json.dumps({"object": "page", "entry": [{"id": page, "messaging": events}]}).encode()
    sig = hmac.new(SIGNING_KEY.encode(), body, hashlib.sha256).hexdigest()
    return client.post(FB, content=body, headers={"X-Hub-Signature-256": f"sha256={sig}"})


def test_verified_webhooks_only(bots):
    client, calls = bots
    assert client.post(TG, json=telegram("/login")).status_code == 403
    assert client.post(TG, content=b"[]", headers=TG_HEADERS).status_code == 400
    params = {"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "00001"}
    check = client.get(FB, params=params)
    assert check.status_code == 200 and check.text == "00001"
    assert check.headers["content-type"].startswith("text/plain")
    assert client.get(FB, params={**params, "hub.verify_token": "fake"}).status_code == 403
    assert client.post(FB, json={}).status_code == 403
    bad = "sha256=" + hmac.new(SIGNING_KEY.encode(), b"{}", hashlib.sha256).hexdigest()
    assert client.post(FB, content=b"{ }", headers={"X-Hub-Signature-256": bad}).status_code == 403
    client.app.state.settings.telegram_webhook_secret = ""
    client.app.state.settings.messenger_app_secret = ""
    client.app.state.settings.messenger_verify_token = ""
    assert client.post(TG, json=telegram("/login")).status_code == 503
    assert client.get(FB, params=params).status_code == 503
    assert send_fb(client, messenger("/login")).status_code == 503
    assert not calls


def test_telegram_private_login_and_public_commands(bots):
    client, calls = bots
    group = {"id": -10001, "type": "supergroup"}
    ignored = [
        telegram("/login", chat=group), telegram("/send CODE", chat=group),
        telegram("@TalkHumanBot /history Bob", chat=group), telegram("hello", chat=group),
        telegram("/translate@OtherBot test", chat=group), telegram("@OtherBot test", chat=group),
        telegram("/login", chat={"type": "private", "id": 202}),
        telegram("/roast ok", **{"from": {"id": 101, "is_bot": True}}),
        telegram("/login", chat={"type": "channel", "id": -1}),
        {"update_id": 22, "edited_message": telegram("/login")["message"]},
    ]
    for index, data in enumerate(ignored):
        data["update_id"] = index
        assert client.post(TG, json=data, headers=TG_HEADERS).status_code == 200
    assert not calls
    with client.app.state.session_factory() as db:
        assert db.scalar(select(LoginToken)) is None
        assert db.scalar(select(WebhookReceipt)) is None
        user = auth_service.register_user(db, "alice", "Alice", "test-password")
        code = auth_service.create_web_to_bot_token(db, user.id).code
    for _ in range(2):
        client.post(TG, json=telegram("/login", 33), headers=TG_HEADERS)
    assert len(calls) == 1
    assert calls[0][0] == "https://api.telegram.org/bot1234:local-bot/sendMessage"
    data = calls[0][1]["json"]
    assert "/auth/bind/" in data["text"] and data["link_preview_options"]["is_disabled"]
    assert data["chat_id"] == 101 and "parse_mode" not in data
    client.post(TG, json=telegram("/bind " + code, 34), headers=TG_HEADERS)
    assert "@alice" in calls[-1][1]["json"]["text"]
    for index, cmd in enumerate(("/roast@talkhumanbot --en one last game", "@TalkHumanBot 改天約"), 35):
        event = telegram(cmd, index, chat=group, message_thread_id=57)
        client.post(TG, json=event, headers=TG_HEADERS)
        data = calls[-1][1]["json"]
        assert data["chat_id"] == -10001 and data["message_thread_id"] == 57
        assert data["text"].startswith(("🍿", "🕊")) and "alice" not in data["text"]
    assert len(calls) == 4


def test_messenger_batch_dedup_and_page_isolation(bots):
    client, calls = bots
    send_fb(client, messenger("/login"), page="999")
    send_fb(
        client, messenger("/login", recipient={"id": "999"}), messenger("/login", sender={"id": "800"}),
        messenger("/login", message={"is_echo": True, "mid": "a", "text": "/login"}),
        messenger("", message={"attachments": [], "mid": "b"}), None, {"read": {}},
        messenger("/login", timestamp=int((utcnow() - timedelta(days=1)).timestamp() * 1000)),
    )
    assert not calls
    for _ in range(2):
        assert send_fb(client, messenger("/lang en"), messenger("/login", "m2")).status_code == 200
    assert len(calls) == 2
    url, request = calls[-1]
    assert url == "https://graph.facebook.com/v27.0/800/messages"
    assert request["headers"] == {"Authorization": "Bearer local-page-token"}
    data = request["json"]
    assert data["recipient"] == {"id": "202"} and data["messaging_type"] == "RESPONSE"
    assert "/auth/bind/" in data["message"]["text"] and "?lang=en" in data["message"]["text"]
    with client.app.state.session_factory() as db:
        assert db.scalar(select(LoginToken)).platform_user_id == "800:202"
    delivery = PrivateDelivery(client.app.state.settings)
    assert not asyncio.run(delivery("messenger", "999:202", "wrong Page"))
    assert not asyncio.run(delivery("telegram", "-101", "group"))
    assert len(calls) == 2


@pytest.fixture
def paired(bots):
    client, calls = bots
    with client.app.state.session_factory() as db:
        for name, platform, address in (("alice", "telegram", "101"), ("bob", "messenger", "800:202")):
            user = auth_service.register_user(db, name, name, "test-password")
            auth_service.link_platform_identity(db, user, platform, address)
    ids = count(1)

    def tg(cmd):
        before = len(calls)
        client.post(TG, json=telegram(cmd, next(ids)), headers=TG_HEADERS)
        assert len(calls) > before and calls[-1][1]["json"]["chat_id"] == 101
        return calls[-1][1]["json"]["text"]

    def fb(cmd):
        before = len(calls)
        send_fb(client, messenger(cmd, str(next(ids))))
        assert len(calls) > before and calls[-1][1]["json"]["messaging_type"] == "RESPONSE"
        return calls[-1][1]["json"]["message"]["text"]

    invite = re.search(r"/pair join \w+", tg("/pair invite"))[0]
    assert "@alice" in fb(invite)
    calls.clear()
    return tg, fb


def test_two_way_relay_only_sends_confirmed_text(bots, paired):
    _, calls = bots
    tg, fb = paired
    preview = tg("/relay 啊你需求一直改，我是要怎麼做啦？")
    cmd = re.search(r"/send \w+", preview)[0]
    assert len(calls) == 1
    assert "MESSENGER" in tg(cmd)
    assert calls[-2][1]["json"] == {
        "recipient": {"id": "202"}, "messaging_type": "UPDATE",
        "message": {"text": "需求一直在變動，我想先確認目前要做的內容。"},
    }
    tg(cmd)
    assert len(calls) == 4
    back = fb("/relay --cat 我想自己休息。")
    assert "TELEGRAM" in fb(re.search(r"/send \w+", back)[0])
    assert calls[-2][1]["json"] == {
        "chat_id": 101, "text": "我想自己休息。 喵。", "link_preview_options": {"is_disabled": True},
    }


def test_messenger_window_reopens_without_resending(bots, paired):
    client, calls = bots
    tg, fb = paired
    cmd = re.search(r"/send \w+", tg("/relay 晚餐吃什麼？"))[0]
    with client.app.state.session_factory() as db:
        db.execute(update(WebhookReceipt).values(messenger_until=utcnow() - timedelta(seconds=1)))
        db.commit()
    assert "24" in tg(cmd)
    assert len(calls) == 2
    # A delivery retry of an old inbound message cannot reset the clock.
    send_fb(client, messenger("/login", "2"))
    assert "24" in tg(cmd) and len(calls) == 3
    fb("/pair")
    assert len(calls) == 4
    assert "MESSENGER" in tg(cmd)
    assert len(calls) == 6


def test_admin_configuration_and_explicit_registration(bots):
    client, calls = bots
    path = "/admin/api/settings/telegram/webhook"
    url = "https://bot.example/webhooks/telegram"
    assert client.post(path, json={"url": url}).status_code == 401
    client.post("/admin/login", data={"password": "local-test-only"})
    secrets = {
        "telegram_webhook_secret": "fresh-secret_1", "telegram_bot_token": "1234:updated-token",
        "messenger_page_access_token": "new-page-token", "messenger_app_secret": "new-app-secret",
        "messenger_verify_token": "new-verify-token",
    }
    result = client.put("/admin/api/settings", json={"updates": secrets})
    assert result.status_code == 200
    with client.app.state.session_factory() as db:
        for key, raw in secrets.items():
            row = db.get(SystemSetting, key)
            assert row.is_secret and raw not in row.value and raw not in result.text
    assert client.post(path, json={"url": "https://other.example/webhooks/telegram"}).status_code == 400
    assert not calls
    assert client.post(path, json={"url": url}).status_code == 200
    assert calls == [("https://api.telegram.org/bot1234:updated-token/setWebhook", {"json": {
        "url": url, "secret_token": "fresh-secret_1", "allowed_updates": ["message"],
    }})]


def test_simulation_never_opens_messenger_window_or_delivers(bots):
    client, calls = bots
    for lang in ("zh-TW", "en"):
        html = client.get(f"/simulator?lang={lang}").text
        assert 'value="telegram"' in html and 'value="messenger"' in html
    for platform in ("telegram", "messenger"):
        response = client.post("/api/simulate", json={
            "platform": platform, "platform_user_id": "800:202", "text": "/login",
        })
        assert "/auth/bind/" in response.json()["reply"]
    with client.app.state.session_factory() as db:
        assert db.scalar(select(WebhookReceipt)) is None
    assert not calls


def test_secret_urls_do_not_reach_access_logs(bots, caplog):
    with caplog.at_level(logging.INFO):
        logging.getLogger("httpx").info("POST %s", "https://api.telegram.org/botsecret123/sendMessage")
        logging.getLogger("uvicorn.access").info("GET %s", "/webhooks/messenger?hub.verify_token=fake_secret")
        logging.getLogger("httpx").info("GET /health")
    assert "secret123" not in caplog.text and "fake_secret" not in caplog.text
    assert "/health" in caplog.text


def test_rejected_relay_is_not_retried(bots, paired, monkeypatch):
    _, calls = bots
    tg, _ = paired
    cmd = re.search(r"/send \w+", tg("/relay 今天先回家。"))[0]

    async def reject(self, url, **kwargs):
        calls.append((url, kwargs))
        if "graph.facebook.com" in url:
            return httpx.Response(400, json={"error": {"message": "unavailable"}})
        return httpx.Response(200, json={"ok": True})

    monkeypatch.setattr(httpx.AsyncClient, "post", reject)
    assert "無法確認" in tg(cmd)
    assert "失效" in tg(cmd)
    assert sum("graph.facebook.com" in url for url, _ in calls) == 1

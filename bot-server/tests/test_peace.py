import asyncio
import base64
import hashlib
import hmac
import time
import json
import re
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app.adapters.delivery import PrivateDelivery
from app.config import Settings
from app.core.engine import HybridEngine
from app.core.skills import SkillLoader
from app.factory import create_app
from app.models import RelaySeat, utcnow
from app.services import auth_service
from app.services.command_router import BotCommandRouter


@pytest.fixture
def settings(tmp_path):
    return Settings(
        _env_file=None, database_url=f"sqlite:///{tmp_path.as_posix()}/demo.db",
        secret_key="x" * 32, admin_password="unit-test-password", ai_provider="demo",
        slack_bot_token="local-test", line_channel_access_token="local-test",
    )


def test_settings(settings):
    with TestClient(create_app(settings), client=("127.0.0.1", 8080)) as client:
        assert client.get("/simulator").status_code == 403
        payload = {"platform_user_id": "u", "text": "/login"}
        assert client.post("/api/simulate", json=payload).status_code == 403
    settings.enable_simulator = True
    with TestClient(create_app(settings)) as client:
        assert client.get("/simulator").status_code == 403
    settings.secret_key = "change-me-to-a-long-random-secret-key"
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        settings.validate_startup()


@pytest.fixture
def chats(settings):
    app = create_app(settings)
    sent = []

    async def deliver(platform, address, text):
        sent.append((platform, address, text))
        return True

    with TestClient(app), app.state.session_factory() as db:
        engine = HybridEngine(settings, SkillLoader(settings.shared_dir))
        router = BotCommandRouter(settings, engine, deliver)
        for platform, name in [("line", "alice"), ("slack", "bob"), ("line", "eve")]:
            user = auth_service.register_user(db, name, name, "test-password")
            auth_service.link_platform_identity(db, user, platform, name)

        def command(name, text):
            db.expire_all()
            platform = "slack" if name == "bob" else "line"
            return asyncio.run(router.handle_message(db, platform, name, text))

        yield command, sent, db, router


def pair(command):
    invite = re.search(r"/pair join (\w+)", command("alice", "/pair invite"))[1]
    assert "@alice" in command("bob", "/pair join " + invite)
    assert "無效" in command("eve", "/pair join " + invite)
    assert "@bob" in command("alice", "/pair")


def test_relay_both_directions(chats):
    cmd, sent, db, _ = chats
    pair(cmd)
    msg = "啊你需求一直改，我是要怎麼做啦？"
    preview = cmd("alice", "/relay " + msg)
    assert msg not in preview and "需求一直在變動" in preview
    assert not sent
    code = re.search(r"/send (\w+)", preview)[0]
    cmd("eve", code)
    cmd("bob", code)
    assert not sent
    assert "SLACK" in cmd("alice", code)
    cmd("alice", code)
    assert sent == [("slack", "bob", "需求一直在變動，我想先確認目前要做的內容。")]
    back = cmd("bob", "/relay --cat 我想自己休息。")
    cmd("bob", re.search(r"/send (\w+)", back)[0])
    assert sent[-1] == ("line", "alice", "我想自己休息。 喵。")
    assert all(not seat.preview for seat in db.query(RelaySeat))


def test_cancel_expire_and_unpair(chats):
    cmd, sent, db, _ = chats
    pair(cmd)

    def preview():
        return re.search(r"/send (\w+)", cmd("bob", "/relay 今天不要再打給我！"))[0]

    first = preview()
    second = preview()
    cmd("bob", first)
    cmd("bob", "/cancel")
    cmd("bob", second)
    third = preview()
    seat = db.query(RelaySeat).filter_by(address="bob").one()
    assert seat.preview.startswith("enc:v1:") and "今天" not in seat.preview
    seat.confirm_until = utcnow() - timedelta(seconds=1)
    db.commit()
    cmd("bob", third)
    fourth = preview()
    cmd("alice", "/unpair")
    cmd("bob", fourth)
    assert not sent and db.query(RelaySeat).count() == 0
    pair(cmd)
    cmd("bob", "/logout")
    assert db.query(RelaySeat).count() == 0


def test_private_delivery_payloads(settings, monkeypatch):
    calls = []

    async def post(self, url, **kwargs):
        calls.append((url, kwargs["json"]))
        return httpx.Response(200, json={"ok": True, "channel": {"id": "D123"}})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    deliver = PrivateDelivery(settings)
    assert asyncio.run(deliver("line", "U1", "早安"))
    assert calls[-1][1] == {"to": "U1", "messages": [{"type": "text", "text": "早安"}]}
    assert asyncio.run(deliver("slack", "U2", "晚安"))
    assert calls[-2][1]["users"] == "U2"
    assert calls[-1][1]["channel"] == "D123" and calls[-1][1]["text"] == "晚安"


def test_refusal_and_provider_contract(settings, monkeypatch):
    engine = HybridEngine(settings, SkillLoader(settings.shared_dir))
    for msg in ("我不想再見面了，請不要再約我。", "這週末不用來找我，我想自己休息。"):
        result = asyncio.run(engine.analyze(msg, msg, "dating", 0))
        assert "尊重" in result.briefing.truth
        assert all("約" not in reply.text for reply in result.briefing.suggested_replies)

    settings.ai_provider = "groq"

    async def fake(provider, prompt, content, schema_kind):
        assert schema_kind == "relay" and json.loads(content)["message"] == "原文"
        return '{"text":"請確認。","analysis":"不應傳送"}', "mock"

    monkeypatch.setattr(engine, "_call_provider", fake)
    with pytest.raises(ValueError):
        asyncio.run(engine.rewrite("原文"))


def test_family_skill_and_narration_do_not_share_history(chats):
    from app.core.catalog import SKILLS
    from app.core.parser import parse_router_result
    from app.services.narrator import public_text

    cmd, _, db, router = chats
    for key in SKILLS:
        assert parse_router_result(json.dumps({"mode": key})).mode == key
    assert "family" in cmd("alice", "/group create 我家 family")
    assert "family" in cmd("alice", "/message 媽 早點回家")
    assert public_text("/login") is None
    assert public_text("/history 媽", mentioned=True) is None
    assert public_text("普通對話") is None
    assert public_text("@講人話 晚安") == "/translate 晚安"
    for text in ["/pair invite", "/history 媽", "/relay 原話", "/bind 123"]:
        reply = asyncio.run(router.handle_message(db, "line", "alice", text, public=True))
        assert "私訊" in reply and "早點" not in reply
    reply = asyncio.run(router.handle_message(db, "line", "alice", "/roast 順手一下", public=True))
    assert "工時" in reply
    assert "早點" not in cmd("alice", "/explain 你好")
    assert "1/8" in cmd("alice", "/history 媽")


def test_shared_examples(settings):
    engine = HybridEngine(settings, SkillLoader(settings.shared_dir))
    for file in (settings.shared_dir / "examples").glob("*.json"):
        for line in json.loads(file.read_text(encoding="utf-8"))["lines"]:
            assert asyncio.run(engine.rewrite(line["raw"])) == line["neutral"]


def test_public_webhooks_require_invocation_and_never_reply_with_private_details(settings, monkeypatch):
    from app.adapters import line, slack

    settings.line_channel_secret = "test-line"
    settings.slack_signing_secret = "test-slack"
    replies = []

    async def capture(channel, text, token):
        replies.append((channel, text))
        return True

    monkeypatch.setattr(line, "send_line_reply", capture)
    monkeypatch.setattr(slack, "send_slack_message", capture)
    app = create_app(settings)
    with TestClient(app) as client, app.state.session_factory() as db:
        user = auth_service.register_user(db, "alice", "Alice", "testpass")
        for platform in ["line", "slack"]:
            auth_service.link_platform_identity(db, user, platform, "U1")

        events = [
            {"type": "message", "source": {"type": "group", "userId": "U1"},
             "message": {"type": "text", "text": text}, "replyToken": "test-reply"}
            for text in ["今天吃什麼", "/login", "/history 私人", "/send ABCD", "/roast 順手一下"]
        ]
        body = json.dumps({"events": events}).encode()
        signature = base64.b64encode(hmac.digest(b"test-line", body, hashlib.sha256)).decode()
        res = client.post("/webhooks/line", content=body, headers={"X-Line-Signature": signature})
        assert res.json()["handled"] == 1
        assert len(replies) == 1 and "工時" in replies[0][1]

        for event_type, text in [
            ("message", "今天吃什麼"), ("message", "/roast 順手一下"),
            ("app_mention", "<@BOT> /pair invite"), ("app_mention", "<@BOT> /history 私人"),
            ("app_mention", "<@BOT> /roast 最後一場"),
        ]:
            body = json.dumps({"type": "event_callback", "event": {
                "type": event_type, "user": "U1", "channel": "C123", "text": text
            }}).encode()
            timestamp = str(int(time.time()))
            digest = hmac.new(b"test-slack", f"v0:{timestamp}:".encode() + body, hashlib.sha256)
            response = client.post("/webhooks/slack/events", content=body, headers={
                "X-Slack-Request-Timestamp": timestamp,
                "X-Slack-Signature": "v0=" + digest.hexdigest(),
            })
            assert response.status_code == 200
        assert len(replies) == 2 and "續集" in replies[1][1]
        assert not db.query(RelaySeat).count()


def test_draft_cannot_cross_rooms_or_be_retried_after_delivery_failure(chats):
    command, sent, db, router = chats
    pair(command)
    stale = re.search(r"/send (\w+)", command("alice", "/relay 請確認明天行程"))[0]
    command("bob", "/unpair")
    pair(command)
    command("alice", stale)
    assert not sent

    async def failed_delivery(platform, address, text):
        sent.append(text)
        return False

    router.deliver = failed_delivery
    confirmation = re.search(r"/send (\w+)", command("alice", "/relay 第二則"))[0]
    assert "無法確認" in command("alice", confirmation)
    command("alice", confirmation)
    assert sent == ["第二則"]


def test_cancelling_while_model_is_busy_discards_the_result(chats, monkeypatch):
    cmd, sent, db, router = chats
    pair(cmd)

    async def delayed_rewrite(content, style):
        await router.handle_message(db, "line", "alice", "/cancel")
        return "不應送出"

    monkeypatch.setattr(router.engine, "rewrite", delayed_rewrite)
    result = cmd("alice", "/relay 請處理")
    assert "取消" in result
    assert not db.query(RelaySeat).filter_by(address="alice").one().preview
    assert not sent


def test_language_preferences_and_humor_are_private(chats):
    command, sent, db, router = chats
    assert "sixth season" in command("alice", "/roast One last game")
    assert "English enabled" in command("alice", "/lang en")
    assert "sixth season" in command("alice", "/roast 最後一場")
    assert "早餐店" in command("alice", "/roast --zh one last game")
    assert "Someday" in command("alice", "/roast 改天約")
    assert "boundary" in command("alice", "/roast Don’t text me about dinner.")
    assert "boundary" in command("alice", "/roast No, thanks. One more game?")
    assert "界線" in command("bob", "/roast --zh Leave me alone. One more game.")
    assert "Peace Relay" in command("alice", "/help")
    assert "和平傳聲筒" in command("bob", "/help")
    assert "direct message" in asyncio.run(router.handle_message(db, "line", "alice", "/lang zh", public=True))
    assert "Peace Relay" in command("alice", "/help")
    assert "尚未" in asyncio.run(router.handle_message(db, "slack", "alice", "/login"))
    assert "invited" in command("alice", "/explain 你要一起嗎")
    assert "scope" in command("alice", "/explain QUICK FAVOR. Check this deck?")
    command("alice", "/lang auto")
    assert "早餐店" in command("alice", "/roast 最後一場")
    assert not sent


def test_relay_language_switch_only_changes_ui(chats):
    command, sent, _, _ = chats
    command("alice", "/lang en-US")
    pair(command)
    assert "請確認是否收到訊息" in command("alice", "/rewrite 你到底有沒有在看訊息？")
    preview = command("alice", "/relay Seriously, I won’t work Friday at 3 PM!!")
    assert "Preview for @bob" in preview
    assert "I won’t work Friday at 3 PM." in preview
    code = re.search(r"/send (\w+)", preview)[0]
    command("alice", "/lang zh-TW")
    command("alice", "/roast --en 最後一場")
    assert not sent
    command("alice", code)
    assert sent == [("slack", "bob", "I won’t work Friday at 3 PM.")]


def test_language_on_portal_and_before_login(settings):
    settings.enable_simulator = True
    with TestClient(create_app(settings), client=("127.0.0.1", 8000)) as client:
        assert 'lang="en-US"' in client.get("/auth", headers={"Accept-Language": "en-GB"}).text
        assert "Send to bot" in client.get("/simulator?lang=en").text
        assert "Create an account" in client.get("/auth").text
        assert "Local admin" in client.get("/admin/login").text
        identity = {"platform": "line", "platform_user_id": "guest"}

        def send(text):
            return client.post("/api/simulate", json={**identity, "text": text}).json()["reply"]

        assert "English" in send("/lang en")
        assert "傳送給 Bot" in client.get("/simulator?lang=zh-TW").text
        link = re.search(r"/auth/bind/\w+\?lang=en", send("/login"))[0]
        assert "Sign in and link" in client.get(link).text
        response = client.post("/admin/login", data={"password": settings.admin_password})
        assert "Talk Human · Local admin" in response.text and "[[users]]" not in response.text


def test_catalogs_and_context_isolation(settings):
    from app.core.i18n import EN, ZH, current_locale, using_locale

    root = settings.shared_dir
    for filename in ("ui.json", "bot.json", "web.json"):
        zh, en = [json.loads((root / "locales" / lang / filename).read_text("utf-8")) for lang in (ZH, EN)]
        assert zh.keys() == en.keys()
        for key in zh:
            pattern = r"\{(\d+)\}" if filename != "ui.json" else r"\{(\w+)\}"
            assert set(re.findall(pattern, zh[key])) == set(re.findall(pattern, en[key])), key
            assert en[key].strip(), key

    loader = SkillLoader(root)
    engine = HybridEngine(settings, loader)
    assert {c["id"] for c in loader.demo["cases"]} == {c["id"] for c in loader.english_demo["cases"]}
    for path in (root / "locales" / EN / "examples").glob("*.json"):
        for line in json.loads(path.read_text(encoding="utf-8"))["lines"]:
            assert engine.relay.rewrite(line["raw"], "neutral") == line["neutral"]
    assert "same language" in engine.relay.build_prompt("Hello", "neutral")

    async def read(lang):
        with using_locale(lang):
            await asyncio.sleep(0)
            return loader.build_analysis_system_prompt("friends") + loader.build_router_system_prompt()

    async def both():
        return await asyncio.gather(read(EN), read(ZH))

    english, chinese = asyncio.run(both())
    assert "American English" in english and not re.search("[一-鿿]", english)
    assert "繁體中文" in chinese and current_locale() == ZH


def test_local_decoders_use_shared_phrases_in_both_languages(chats, monkeypatch):
    from app.core.i18n import using_locale
    from app.services.narrator import public_text

    cmd, sent, db, router = chats
    router.engine.settings.ai_provider = "groq"
    router.engine.settings.groq_api_key = "unit-test"

    async def unexpected(*args, **kwargs):
        pytest.fail("Offline tools must not call a provider")

    monkeypatch.setattr(router.engine, "_call_provider", unexpected)
    tools = router.engine.skills.peace
    for mode in ("office", "culture"):
        for topic in tools.data[mode]:
            for lang in ("zh-TW", "en-US"):
                with using_locale(lang):
                    for source in ("zh-TW", "en-US"):
                        text = topic[source]["example"]
                        assert topic[lang]["reply"] in tools.decode(mode, text)
    assert "哪一段" in cmd("alice", "/office 你再想想")
    assert "In Taiwan" in cmd("alice", "/culture --en 改天約")
    assert "線索有限" in cmd("alice", "/culture 今天天氣晴")
    assert "8/100" in cmd("alice", "/peace Seriously, why the hell are we meeting?!")
    assert "菜單" in cmd("alice", "/popcorn 五家都不要？｜五家都是拉麵！")
    assert "cuisines" in cmd("alice", "/popcorn --en Five taco places\nanything")
    assert "兩句" in cmd("alice", "/popcorn 開個會")
    assert public_text("/today") is None
    assert "私訊" in asyncio.run(router.handle_message(db, "line", "alice", "/today", public=True))
    for command in ["/office", "/culture", "/popcorn", "/peace"]:
        text = command + " --en Please stop texting me" + (" | one last game" if command == "/popcorn" else "")
        assert public_text(text) == text
        result = asyncio.run(router.handle_message(db, "line", "alice", text, public=True))
        assert "boundary" in result and "sixth season" not in result
    assert not sent


def test_daily_peace_counts_only_confirmed_improvements(chats, monkeypatch):
    from app.services import peace_service

    cmd, sent, db, router = chats
    monkeypatch.setattr(peace_service, "today", lambda: "2026-12-14")
    pair(cmd)
    assert "0 次" in cmd("alice", "/today")
    preview = cmd("alice", "/relay 你到底有沒有在看訊息？")
    assert "76 → 100" in preview
    assert "0 次" in cmd("alice", "/today")
    code = re.search(r"/send (\w+)", preview)[0]
    assert "+1" in cmd("alice", code)
    cmd("alice", code)
    assert sent == [("slack", "bob", "請確認是否收到訊息。")]
    assert "1 次" in cmd("alice", "/today")
    assert "0 次" in cmd("bob", "/today")
    for text in ("今天開會", "不要再打給我！！"):
        preview = cmd("alice", "/relay " + text)
        cmd("alice", re.search(r"/send (\w+)", preview)[0])
    cmd("alice", "/relay 很煩！！")
    cmd("alice", "/cancel")
    assert "1 次" in cmd("alice", "/today")
    again = cmd("alice", "/relay 你到底有沒有在看訊息？")
    cmd("alice", re.search(r"/send (\w+)", again)[0])
    assert "2 次" in cmd("alice", "/today")
    router.deliver = None
    assert "0 次" in cmd("alice", "/today")
    monkeypatch.setattr(peace_service, "today", lambda: "2026-12-15")

    async def fail(*args):
        return False

    router.deliver = fail
    assert "0 次" in cmd("alice", "/today")
    code = re.search(r"/send (\w+)", cmd("alice", "/relay 你到底有沒有在看訊息？"))[0]
    assert "無法確認" in cmd("alice", code)
    assert "0 次" in cmd("alice", "/today")
    async def succeed(*args):
        return True

    router.deliver = succeed
    code = re.search(r"/send (\w+)", cmd("alice", "/relay 你到底有沒有在看訊息？"))[0]
    cmd("alice", code)
    assert "1 次" in cmd("alice", "/today")

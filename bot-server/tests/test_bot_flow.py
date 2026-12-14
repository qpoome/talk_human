from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from pathlib import Path
from urllib.parse import urlencode

from fastapi.testclient import TestClient

from app.adapters import slack as slack_adapter
from app.config import Settings
from app.core.security import SECRET_ENC_PREFIX
from app.factory import create_app
from app.models import SystemSetting


def make_test_client(tmp_path: Path) -> TestClient:
    db_file = tmp_path / "test_bot.db"
    settings = Settings(
        _env_file=None,
        app_base_url="http://testserver",
        secret_key="unit-test-secret-key".ljust(32, "0"),
        admin_password="test-admin-password",
        enable_simulator=True,
        database_url=f"sqlite:///{db_file.as_posix()}",
        memory_window_size=6,
        ai_provider="demo",
        line_channel_secret="line-test-secret",
        line_channel_access_token="",
        slack_signing_secret="slack-test-secret",
        slack_bot_token="",
    )
    app = create_app(custom_settings=settings)
    return TestClient(app, client=("127.0.0.1", 5000))


def test_cross_platform_login_groups_and_message_isolation(tmp_path: Path) -> None:
    with make_test_client(tmp_path) as client:
        # 1. Unauthenticated LINE user is blocked from /message and receives a bind link
        r1 = client.post(
            "/api/simulate",
            json={
                "platform": "line",
                "platform_user_id": "U_line_alice",
                "text": "/message 王主管 明天開會前我不想看到意外",
            },
        )
        assert r1.status_code == 200
        reply1 = r1.json()["reply"]
        assert "尚未從 LINE 完成登入" in reply1
        match = re.search(r"/auth/bind/([A-Z0-9]+)", reply1)
        assert match is not None
        line_bind_code = match.group(1)

        # 2. Alice opens bind link and registers unified account
        r_bind_page = client.get(f"/auth/bind/{line_bind_code}")
        assert r_bind_page.status_code == 200
        assert "LINE" in r_bind_page.text

        r_reg = client.post(
            "/auth/register",
            data={
                "username": "alice",
                "display_name": "Alice",
                "password": "password123",
                "bind_code": line_bind_code,
            },
            follow_redirects=False,
        )
        assert r_reg.status_code == 303

        # 3. Same user Alice messages from Slack -> links to SAME unified account
        r_slack_login = client.post(
            "/api/simulate",
            json={
                "platform": "slack",
                "platform_user_id": "U_slack_alice",
                "text": "/login",
            },
        )
        slack_code = re.search(r"/auth/bind/([A-Z0-9]+)", r_slack_login.json()["reply"]).group(1)
        # Alice logs into her existing account via the Slack bind link
        client.cookies.clear()
        r_slack_bind = client.post(
            "/auth/login",
            data={
                "username": "alice",
                "password": "password123",
                "bind_code": slack_code,
            },
            follow_redirects=False,
        )
        assert r_slack_bind.status_code == 303

        # 4. Creating group on LINE is immediately visible from Slack!
        r_create = client.post(
            "/api/simulate",
            json={
                "platform": "line",
                "platform_user_id": "U_line_alice",
                "text": "/group create 公司群 workplace",
            },
        )
        create_reply = r_create.json()["reply"]
        assert "公司群" in create_reply
        group_id = re.search(r"(grp_[a-f0-9]+)", create_reply).group(1)

        r_whoami = client.post(
            "/api/simulate",
            json={
                "platform": "slack",
                "platform_user_id": "U_slack_alice",
                "text": "/whoami",
            },
        )
        whoami = r_whoami.json()["reply"]
        assert "LINE(" in whoami
        assert "SLACK(" in whoami
        assert group_id in whoami

        # 5. Alice analyzes messages for 王主管 across LINE & Slack with sliding window memory
        r_msg1 = client.post(
            "/api/simulate",
            json={
                "platform": "line",
                "platform_user_id": "U_line_alice",
                "text": "/message 王主管 這案子老闆很看重喔，你再想想明天怎麼交差",
            },
        )
        msg1_reply = r_msg1.json()["reply"]
        assert "📌 字面重點" in msg1_reply
        assert "🎯 可能解讀與下一步" in msg1_reply
        assert "📊 情緒／訊號雷達" in msg1_reply
        assert "💬 高情商推薦回覆" in msg1_reply
        assert "參考上下文 0 輪" in msg1_reply

        r_me = client.post(
            "/api/simulate",
            json={
                "platform": "slack",
                "platform_user_id": "U_slack_alice",
                "text": "/me 王主管 收到，請問客戶新調整的重點是哪幾項？",
            },
        )
        assert "2/6 輪" in r_me.json()["reply"]

        r_msg2 = client.post(
            "/api/simulate",
            json={
                "platform": "slack",
                "platform_user_id": "U_slack_alice",
                "text": "/message 王主管 自己去看上次會議紀錄啊，這點小事都要問？",
            },
        )
        assert "參考上下文 2 輪" in r_msg2.json()["reply"]

        # 6. Target isolation: different {姓名} inside same group starts with 0 context
        r_other_target = client.post(
            "/api/simulate",
            json={
                "platform": "line",
                "platform_user_id": "U_line_alice",
                "text": "/message 小陳 順手幫我拉一下報表吧",
            },
        )
        assert "參考上下文 0 輪" in r_other_target.json()["reply"]

        # 7. Second user Bob registers on web, binds via /bind <code>, and joins 公司群 by group_id
        client.cookies.clear()
        client.post(
            "/auth/register",
            data={"username": "bob", "display_name": "Bob", "password": "password123"},
            follow_redirects=False,
        )
        r_gen = client.post("/auth/generate-code", follow_redirects=False)
        bob_code = re.search(r"bind_code_out=([A-Z0-9]+)", r_gen.headers["location"]).group(1)

        r_bob_bind = client.post(
            "/api/simulate",
            json={
                "platform": "slack",
                "platform_user_id": "U_slack_bob",
                "text": f"/bind {bob_code}",
            },
        )
        assert "綁定成功" in r_bob_bind.json()["reply"]

        r_bob_join = client.post(
            "/api/simulate",
            json={
                "platform": "slack",
                "platform_user_id": "U_slack_bob",
                "text": f"/group join {group_id}",
            },
        )
        assert "成功加入" in r_bob_join.json()["reply"]

        r_members = client.post(
            "/api/simulate",
            json={
                "platform": "slack",
                "platform_user_id": "U_slack_bob",
                "text": "/group members",
            },
        )
        members_reply = r_members.json()["reply"]
        assert "共 2 人" in members_reply
        assert "@alice" in members_reply
        assert "@bob" in members_reply

        def command(uid, text):
            return client.post("/api/simulate", json={
                "platform": "slack", "platform_user_id": uid, "text": text
            }).json()["reply"]

        assert "還沒有任何對象" in command("U_slack_bob", "/targets")
        assert "尚無" in command("U_slack_bob", "/history 王主管")
        assert not client.get(f"/auth/api/groups/{group_id}").json()["targets"]
        assert "參考上下文 0 輪" in command("U_slack_bob", "/message 王主管 請確認")
        assert "刪除 1 筆" in command("U_slack_bob", "/clear 王主管")
        assert "自己去看" in command("U_slack_alice", "/history 王主管")


def test_line_and_slack_webhook_signatures(tmp_path: Path) -> None:
    with make_test_client(tmp_path) as client:
        # LINE signature rejection
        line_payload = json.dumps(
            {
                "events": [
                    {
                        "type": "message",
                        "replyToken": "tok_123",
                        "source": {"type": "user", "userId": "U_line_test"},
                        "message": {"type": "text", "text": "/login"},
                    }
                ]
            }
        ).encode("utf-8")

        bad_line = client.post(
            "/webhooks/line",
            content=line_payload,
            headers={"Content-Type": "application/json", "X-Line-Signature": "wrong"},
        )
        assert bad_line.status_code == 401

        valid_sig = base64.b64encode(
            hmac.new(b"line-test-secret", line_payload, hashlib.sha256).digest()
        ).decode("ascii")
        ok_line = client.post(
            "/webhooks/line",
            content=line_payload,
            headers={"Content-Type": "application/json", "X-Line-Signature": valid_sig},
        )
        assert ok_line.status_code == 200
        assert ok_line.json()["handled"] == 1

        # Slack Slash Command signature verification
        ts = str(int(time.time()))
        form_body = urlencode(
            {
                "command": "/login",
                "text": "",
                "user_id": "U_slack_cmd",
                "user_name": "tester",
            }
        ).encode("utf-8")
        slack_sig = (
            "v0="
            + hmac.new(
                b"slack-test-secret",
                f"v0:{ts}:{form_body.decode('utf-8')}".encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
        )

        bad_slack = client.post(
            "/webhooks/slack/commands",
            content=form_body,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Slack-Request-Timestamp": ts,
                "X-Slack-Signature": "v0=invalid",
            },
        )
        assert bad_slack.status_code == 401

        ok_slack = client.post(
            "/webhooks/slack/commands",
            content=form_body,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Slack-Request-Timestamp": ts,
                "X-Slack-Signature": slack_sig,
            },
        )
        assert ok_slack.status_code == 200
        assert ok_slack.json()["response_type"] == "ephemeral"
        assert "/auth/bind/" in ok_slack.json()["text"]


def test_admin_console_monitoring_and_live_settings_persistence(tmp_path: Path) -> None:
    db_file = tmp_path / "admin_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    def build_client() -> TestClient:
        settings = Settings(
            _env_file=None,
            app_base_url="http://testserver",
            secret_key="admin-test-secret".ljust(32, "0"),
            admin_password="init_admin_pw",
            enable_simulator=True,
            database_url=db_url,
            memory_window_size=8,
            ai_provider="demo",
        )
        return TestClient(create_app(custom_settings=settings))

    with build_client() as client:
        # 1. Unauthenticated admin API rejected
        assert client.get("/admin/api/overview").status_code == 401

        # 2. Seed two users & a shared group via portal + simulator
        client.post(
            "/auth/register",
            data={"username": "alice", "display_name": "Alice", "password": "password123"},
            follow_redirects=False,
        )
        client.post(
            "/auth/groups/create",
            data={"name": "公司群", "default_mode": "workplace"},
            follow_redirects=False,
        )
        # Create a second group and test user switching back to first group
        client.post(
            "/auth/groups/create",
            data={"name": "曖昧群", "default_mode": "dating"},
            follow_redirects=False,
        )

        # Admin logs in
        bad_login = client.post(
            "/admin/login", data={"password": "wrong"}, follow_redirects=False
        )
        assert bad_login.status_code == 303
        assert "err=" in bad_login.headers["location"]

        ok_login = client.post(
            "/admin/login", data={"password": "init_admin_pw"}, follow_redirects=False
        )
        assert ok_login.status_code == 303
        assert ok_login.headers["location"] == "/admin"

        # 3. Admin overview monitors users & groups
        ov = client.get("/admin/api/overview")
        assert ov.status_code == 200
        data = ov.json()
        assert data["stats"]["total_users"] == 1
        assert data["stats"]["total_groups"] == 2
        company_group = next(g for g in data["groups"] if g["name"] == "公司群")
        company_gid = company_group["id"]

        # 4. Portal user selects 公司群 & inspects members
        r_sel = client.post(f"/auth/groups/{company_gid}/select", follow_redirects=False)
        assert r_sel.status_code == 303

        r_detail = client.get(f"/auth/api/groups/{company_gid}")
        assert r_detail.status_code == 200
        detail = r_detail.json()
        assert detail["is_active"] is True
        assert len(detail["members"]) == 1
        assert detail["members"][0]["username"] == "alice"

        # Non-member cannot inspect 公司群 (403)
        other_client = build_client()
        with other_client:
            other_client.post(
                "/auth/register",
                data={"username": "outsider", "display_name": "Outsider", "password": "password123"},
                follow_redirects=False,
            )
            assert other_client.get(f"/auth/api/groups/{company_gid}").status_code == 403

        # 5. Admin saves LINE, Slack & Model settings; secrets stay masked and persist across blank updates
        put_res = client.put(
            "/admin/api/settings",
            json={
                "updates": {
                    "app_base_url": "https://bot.example.com",
                    "line_channel_secret": "line_sec_999999",
                    "slack_bot_token": "xoxb-secret-token-888",
                    "gemini_api_key": "AIzaSySecretKey12345",
                    "gemini_model": "gemini-3.5-flash-lite",
                    "memory_window_size": 10,
                    "ai_provider": "demo",
                }
            },
        )
        assert put_res.status_code == 200
        saved = put_res.json()["settings"]
        assert saved["memory_window_size"] == 10
        assert saved["line_channel_secret"]["configured"] is True
        assert "999999" not in saved["line_channel_secret"]["masked"]
        assert saved["slack_bot_token"]["configured"] is True
        assert saved["gemini_model"] == "gemini-3.5-flash-lite"

        # Sending blank secret preserves existing secret
        put_res2 = client.put(
            "/admin/api/settings",
            json={"updates": {"line_channel_secret": "", "memory_window_size": 9}},
        )
        assert put_res2.status_code == 200
        assert put_res2.json()["settings"]["line_channel_secret"]["configured"] is True
        assert put_res2.json()["settings"]["memory_window_size"] == 9

        # Live AI engine test works
        ai_test = client.post("/admin/api/settings/test-ai")
        assert ai_test.status_code == 200
        assert ai_test.json()["ok"] is True
        assert ai_test.json()["truth"]

        # Change admin password
        pw_res = client.post(
            "/admin/api/password",
            json={"current_password": "init_admin_pw", "new_password": "new_strong_pw"},
        )
        assert pw_res.status_code == 200

    # 6. Verify settings & updated admin password persist after server restart!
    with build_client() as restarted:
        assert (
            restarted.post(
                "/admin/login", data={"password": "init_admin_pw"}, follow_redirects=False
            ).headers["location"].startswith("/admin/login?err=")
        )
        ok_new = restarted.post(
            "/admin/login", data={"password": "new_strong_pw"}, follow_redirects=False
        )
        assert ok_new.headers["location"] == "/admin"

        cfg = restarted.get("/admin/api/settings").json()
        assert cfg["app_base_url"] == "https://bot.example.com"
        assert cfg["memory_window_size"] == 9
        assert cfg["gemini_model"] == "gemini-3.5-flash-lite"
        assert cfg["line_channel_secret"]["configured"] is True
        assert cfg["slack_bot_token"]["configured"] is True


def test_webhook_fail_closed_when_secrets_unconfigured(tmp_path: Path) -> None:
    db_file = tmp_path / "fail_closed.db"
    settings = Settings(
        _env_file=None,
        app_base_url="http://testserver",
        secret_key="fail-closed-secret".ljust(32, "0"),
        admin_password="test-admin-password",
        database_url=f"sqlite:///{db_file.as_posix()}",
        line_channel_secret="",
        slack_signing_secret="",
    )
    with TestClient(create_app(custom_settings=settings)) as client:
        r_line = client.post("/webhooks/line", json={"events": []})
        assert r_line.status_code == 503

        r_slack_ev = client.post("/webhooks/slack/events", json={"type": "event_callback"})
        assert r_slack_ev.status_code == 503

        r_slack_cmd = client.post(
            "/webhooks/slack/commands",
            content=b"command=%2Flogin&user_id=U1",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert r_slack_cmd.status_code == 503


def test_slack_async_response_url_and_retry_dedup(tmp_path: Path, monkeypatch) -> None:
    delivered: list[tuple[str, str]] = []

    async def fake_send_response_url(response_url: str, text: str, replace_original: bool = True) -> bool:
        delivered.append((response_url, text))
        return True

    monkeypatch.setattr(slack_adapter, "send_slack_response_url", fake_send_response_url)

    def sign_slack(body: bytes, secret: str = "slack-test-secret") -> dict[str, str]:
        ts = str(int(time.time()))
        sig = (
            "v0="
            + hmac.new(
                secret.encode("utf-8"),
                f"v0:{ts}:{body.decode('utf-8')}".encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
        )
        return {
            "X-Slack-Request-Timestamp": ts,
            "X-Slack-Signature": sig,
        }

    with make_test_client(tmp_path) as client:
        # Prepare an authenticated Slack user with an active group
        client.post(
            "/auth/register",
            data={"username": "slack_u", "display_name": "SlackUser", "password": "password123"},
            follow_redirects=False,
        )
        r_gen = client.post("/auth/generate-code", follow_redirects=False)
        bind_code = re.search(r"bind_code_out=([A-Z0-9]+)", r_gen.headers["location"]).group(1)
        client.post(
            "/api/simulate",
            json={"platform": "slack", "platform_user_id": "U_async_1", "text": f"/bind {bind_code}"},
        )
        client.post(
            "/api/simulate",
            json={
                "platform": "slack",
                "platform_user_id": "U_async_1",
                "text": "/group create 測試群 workplace",
            },
        )

        # 1. Valid Slack response_url -> immediate ACK + background full briefing delivery
        valid_url = "https://hooks.slack.com/commands/T0001/123456/abcdef"
        body = urlencode(
            {
                "command": "/message",
                "text": "王主管 明天開會前我不想看到任何意外",
                "user_id": "U_async_1",
                "user_name": "slack_u",
                "response_url": valid_url,
            }
        ).encode("utf-8")
        headers = {"Content-Type": "application/x-www-form-urlencoded", **sign_slack(body)}
        resp = client.post("/webhooks/slack/commands", content=body, headers=headers)
        assert resp.status_code == 200
        assert resp.json()["response_type"] == "ephemeral"
        assert "⏳" in resp.json()["text"]
        assert len(delivered) == 1
        assert delivered[0][0] == valid_url
        assert "📌 字面重點" in delivered[0][1]

        # 2. Untrusted response_url (SSRF attempt) -> never dispatched to external host
        delivered.clear()
        evil_body = urlencode(
            {
                "command": "/message",
                "text": "王主管 進度呢",
                "user_id": "U_async_1",
                "user_name": "slack_u",
                "response_url": "https://evil.example.com/steal",
            }
        ).encode("utf-8")
        evil_headers = {"Content-Type": "application/x-www-form-urlencoded", **sign_slack(evil_body)}
        evil_resp = client.post("/webhooks/slack/commands", content=evil_body, headers=evil_headers)
        assert evil_resp.status_code == 200
        assert len(delivered) == 0
        assert "📌 字面重點" in evil_resp.json()["text"]

        # 3. Slack Events API retry header is ignored to prevent duplicate processing
        ev_body = json.dumps(
            {
                "type": "event_callback",
                "event": {
                    "type": "message",
                    "user": "U_async_1",
                    "channel": "C123",
                    "text": "/message 王主管 重複測試",
                },
            }
        ).encode("utf-8")
        ev_headers = {
            "Content-Type": "application/json",
            "X-Slack-Retry-Num": "1",
            **sign_slack(ev_body),
        }
        ev_resp = client.post("/webhooks/slack/events", content=ev_body, headers=ev_headers)
        assert ev_resp.status_code == 200
        assert ev_resp.json() == {"ok": True, "ignored": "retry"}


def test_system_settings_secret_encryption_and_legacy_plaintext(tmp_path: Path) -> None:
    db_file = tmp_path / "enc_test.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    def build_app():
        settings = Settings(
            _env_file=None,
            app_base_url="http://testserver",
            secret_key="encryption-test-secret-key".ljust(32, "0"),
            admin_password="pw_enc_123",
            database_url=db_url,
        )
        return create_app(custom_settings=settings)

    app1 = build_app()
    with TestClient(app1) as client:
        client.post("/admin/login", data={"password": "pw_enc_123"}, follow_redirects=False)
        res = client.put(
            "/admin/api/settings",
            json={
                "updates": {
                    "gemini_api_key": "AIzaSyTopSecretPlaintext999",
                    "line_channel_secret": "line_raw_secret_abc",
                }
            },
        )
        assert res.status_code == 200

        # Inspect raw DB rows: secrets must be encrypted at rest
        with app1.state.session_factory() as db:
            gem_row = db.get(SystemSetting, "gemini_api_key")
            line_row = db.get(SystemSetting, "line_channel_secret")
            assert gem_row is not None and gem_row.value.startswith(SECRET_ENC_PREFIX)
            assert "AIzaSyTopSecretPlaintext999" not in gem_row.value
            assert line_row is not None and line_row.value.startswith(SECRET_ENC_PREFIX)
            assert "line_raw_secret_abc" not in line_row.value

            # Simulate a legacy plaintext row already present in MariaDB
            db.add(
                SystemSetting(
                    key="groq_api_key",
                    value="gsk_legacy_plaintext_key",
                    is_secret=True,
                )
            )
            db.commit()

    # After restart, both encrypted rows and legacy plaintext rows hydrate cleanly
    app2 = build_app()
    with TestClient(app2):
        assert app2.state.settings.gemini_api_key == "AIzaSyTopSecretPlaintext999"
        assert app2.state.settings.line_channel_secret == "line_raw_secret_abc"
        assert app2.state.settings.groq_api_key == "gsk_legacy_plaintext_key"


def test_gemini_503_retries_and_falls_back_to_secondary_model(monkeypatch) -> None:
    import asyncio
    import httpx
    from app.core import engine as engine_mod
    from app.core.skills import SkillLoader

    called_urls: list[str] = []

    async def no_sleep(_sec: float) -> None:
        return None

    monkeypatch.setattr(engine_mod.asyncio, "sleep", no_sleep)

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url: str, headers=None, json=None):
            called_urls.append(url)
            req = httpx.Request("POST", url)
            if "gemini-3.5-flash-lite" in url:
                return httpx.Response(
                    503,
                    request=req,
                    json={"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}},
                )
            briefing_json = {
                "detected_mode": "workplace",
                "truth": "主管只是想確認交付時程。",
                "core_intent": "對齊進度與截止時間。",
                "action_items": ["回覆明確完成時間"],
                "radar": [
                    {"label": "情緒雜訊值", "score": 70, "level": "medium"},
                    {"label": "真實急迫度", "score": 60, "level": "medium"},
                ],
                "suggested_replies": [
                    {"style": "專業對齊版", "text": "收到，預計明天中午前提供初版。"},
                    {"style": "佛系保命版", "text": "了解，我先整理進度等等同步。"},
                ],
            }
            return httpx.Response(
                200,
                request=req,
                json={"candidates": [{"content": {"parts": [{"text": json_dumps(briefing_json)}]}}]},
            )

    json_dumps = json.dumps
    monkeypatch.setattr(engine_mod.httpx, "AsyncClient", FakeAsyncClient)

    settings = Settings(
        _env_file=None,
        ai_provider="gemini",
        gemini_api_key="AIzaFakeKeyForFallbackTest",
        gemini_model="gemini-3.5-flash-lite",
    )
    hybrid = engine_mod.HybridEngine(settings=settings, skill_loader=SkillLoader(settings.shared_dir))
    out = asyncio.run(
        hybrid.analyze(
            context_prompt="測試上下文",
            latest_message="明天開會前我要看到",
            requested_mode="workplace",
            window_turns_used=0,
        )
    )
    # 2 attempts on primary (503 -> retry 503) + 1 attempt on fallback (200)
    assert len(called_urls) == 3
    assert "gemini-3.5-flash-lite" in called_urls[0]
    assert "gemini-3.5-flash-lite" in called_urls[1]
    assert "gemini-3.6-flash" in called_urls[2]
    assert "gemini-3.6-flash (自動備援)" in out.model_label
    assert out.briefing.truth == "主管只是想確認交付時程。"


def test_parser_repairs_newlines_trailing_commas_and_think_blocks() -> None:
    from app.core.parser import parse_briefing_result

    messy_llm_output = """<think>
Let me think about {this} carefully...
</think>
Here is the JSON:
{
  "detected_mode": "dating",
  "truth": "她其實在試探你週末有沒有空，
不是真的隨便。",
  "core_intent": "希望你主動提出具體邀約。",
  "action_items": ["直接提出時間與地點",],
  "radar": [
    {"label": "曖昧丟球率", "score": 88, "level": "high",},
    {"label": "反話指數", "score": 76, "level": "high"},
  ],
  "suggested_replies": [
    {"style": "幽默接球版", "text": "那這週六晚上拉麵店見？
我請客！",},
    {"style": "直球升溫版", "text": "這週六我剛好有空，一起去吃拉麵吧！"},
  ],
}
Hope this helps! {extra}"""

    briefing = parse_briefing_result(messy_llm_output, "dating")
    assert briefing.detected_mode == "dating"
    assert "試探你週末有沒有空" in briefing.truth
    assert len(briefing.radar) == 2
    assert len(briefing.suggested_replies) == 2
    assert "我請客！" in briefing.suggested_replies[0].text


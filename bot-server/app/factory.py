from __future__ import annotations

from collections.abc import Generator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from .adapters.delivery import PrivateDelivery
from .adapters.line import create_line_router
from .adapters.slack import create_slack_router
from .config import Settings, get_settings
from .core.engine import HybridEngine
from .core.skills import SkillLoader
from .database import build_engine, build_session_factory, get_db_generator, init_tables
from .schemas import SimulateRequest, SimulateResponse
from .services import config_service
from .services.command_router import BotCommandRouter
from .web.admin import create_admin_router
from .web.portal import create_portal_router


def create_app(custom_settings: Settings | None = None) -> FastAPI:
    settings = custom_settings or get_settings()
    db_engine = build_engine(settings.database_url)
    session_factory = build_session_factory(db_engine)

    skill_loader = SkillLoader(settings.shared_dir)
    ai_engine = HybridEngine(settings=settings, skill_loader=skill_loader)
    command_router = BotCommandRouter(settings, ai_engine, PrivateDelivery(settings))
    simulator = BotCommandRouter(settings, ai_engine)

    def get_db() -> Generator[Session, None, None]:
        yield from get_db_generator(session_factory)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        settings.validate_startup()
        init_tables(db_engine)
        # Hydrate persisted LINE / Slack / AI model settings from the database on startup
        with session_factory() as db:
            config_service.apply_db_settings_to_runtime(db, settings)
        yield
        db_engine.dispose()

    app = FastAPI(
        title="talk-human Bot Server",
        description="講人話（talk-human）多平台 Bot（LINE / Slack 跨平台登入、團體分群、滑動視窗記憶、SQLite / MariaDB）",
        version="0.1.0",
        lifespan=lifespan,
    )

    # Expose internals on app.state for tests / inspection
    app.state.settings = settings
    app.state.db_engine = db_engine
    app.state.session_factory = session_factory

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse(url="/portal", status_code=302)

    @app.get("/portal", include_in_schema=False)
    def portal_alias() -> RedirectResponse:
        return RedirectResponse(url="/auth", status_code=302)

    @app.get("/health")
    def health() -> dict[str, object]:
        return {
            "status": "ok",
            "ai_provider": settings.ai_provider,
            "memory_window_size": settings.memory_window_size,
            "simulator_enabled": settings.enable_simulator,
        }

    # User Portal + Local Admin Console + LINE & Slack Webhooks / OAuth
    app.include_router(create_portal_router(settings, get_db))
    app.include_router(create_admin_router(settings, ai_engine, get_db))
    app.include_router(create_line_router(settings, command_router, get_db))
    app.include_router(create_slack_router(settings, command_router, get_db, session_factory))

    # Local Bot Simulator (for testing LINE / Slack flows without external webhooks)
    def require_simulator(request: Request) -> None:
        if not settings.enable_simulator or not request.client or request.client.host not in {"127.0.0.1", "::1"}:
            raise HTTPException(status_code=403, detail="Local simulator disabled.")

    @app.post("/api/simulate", response_model=SimulateResponse, tags=["simulator"], dependencies=[Depends(require_simulator)])
    async def simulate_chat(
        payload: SimulateRequest,
        db: Session = Depends(get_db),
    ) -> SimulateResponse:
        reply = await simulator.handle_message(
            db=db,
            platform=payload.platform,
            platform_user_id=payload.platform_user_id,
            raw_text=payload.text,
        )
        return SimulateResponse(
            platform=payload.platform,
            platform_user_id=payload.platform_user_id,
            reply=reply,
        )

    @app.get("/simulator", response_class=HTMLResponse, include_in_schema=False, dependencies=[Depends(require_simulator)])
    def simulator_page() -> HTMLResponse:
        return HTMLResponse(
            """<!doctype html>
<html lang="zh-Hant">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Bot 模擬器 · LINE / Slack 測試台</title>
  <style>
    body { margin:0; background:#0b0e14; color:#f1f5f9; font-family:'Inter','Noto Sans TC',system-ui,sans-serif; padding:24px 16px; }
    .box { max-width:860px; margin:0 auto; background:#151b28; border:1px solid rgba(148,163,184,0.2); border-radius:16px; padding:20px; }
    .row { display:flex; gap:10px; flex-wrap:wrap; margin-bottom:12px; }
    select, input, textarea { background:#0e131d; color:#f1f5f9; border:1px solid rgba(148,163,184,0.25); border-radius:8px; padding:9px 11px; font-size:14px; }
    textarea { width:100%; min-height:74px; }
    button { background:#6366f1; color:#fff; border:none; border-radius:8px; padding:9px 16px; font-weight:600; cursor:pointer; }
    .chips { display:flex; gap:6px; flex-wrap:wrap; margin:8px 0 12px; }
    .chip { background:#1e2638; border:1px solid rgba(148,163,184,0.25); color:#cbd5e1; border-radius:999px; padding:4px 10px; font-size:12px; cursor:pointer; }
    #log { background:#0e131d; border:1px solid rgba(148,163,184,0.18); border-radius:12px; padding:14px; min-height:280px; max-height:460px; overflow-y:auto; white-space:pre-wrap; font-size:13.5px; line-height:1.55; margin-bottom:12px; }
    .entry { margin-bottom:14px; padding-bottom:12px; border-bottom:1px solid rgba(148,163,184,0.12); }
    .u { color:#38bdf8; font-weight:600; }
    .b { color:#e2e8f0; margin-top:6px; }
    a { color:#38bdf8; }
  </style>
</head>
<body>
  <div class="box">
    <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
      <h2 style="margin:0;">🧪 LINE / Slack Bot 本機測試模擬器</h2>
      <a href="/auth">前往登入與團體入口 →</a>
    </div>
    <div class="row">
      <select id="platform">
        <option value="line">LINE</option>
        <option value="slack">Slack</option>
      </select>
      <input id="uid" value="U_line_alice_001" placeholder="平台 User ID" style="flex:1;min-width:200px;" />
    </div>
    <div class="chips">
      <button type="button" class="chip" data-cmd="/login">/login</button>
      <button type="button" class="chip" data-cmd="/pair">/pair</button>
      <button type="button" class="chip" data-cmd="/pair invite">/pair invite</button>
      <button type="button" class="chip" data-cmd="/relay 你每次都說隨便，講了五家你又都不要，到底要吃什麼啦！">/relay 晚餐</button>
      <button type="button" class="chip" data-cmd="/whoami">/whoami</button>
      <button type="button" class="chip" data-cmd="/group create 公司群 workplace">/group create 公司群 workplace</button>
      <button type="button" class="chip" data-cmd="/group list">/group list</button>
      <button type="button" class="chip" data-cmd="/message 王主管 這案子老闆很看重喔，你再想想明天怎麼交差">/message 王主管 …</button>
      <button type="button" class="chip" data-cmd="/me 王主管 收到，請問客戶新調整的重點是哪幾項？">/me 王主管 …</button>
      <button type="button" class="chip" data-cmd="/history 王主管">/history 王主管</button>
    </div>
    <div id="log"></div>
    <textarea id="msg" placeholder="輸入指令，例如：/message 王主管 明天開會前我不想看到任何意外"></textarea>
    <div style="margin-top:8px;display:flex;justify-content:flex-end;">
      <button id="send">傳送給 Bot</button>
    </div>
  </div>
  <script>
    const log = document.getElementById('log');
    const msg = document.getElementById('msg');
    const platform = document.getElementById('platform');
    const uid = document.getElementById('uid');
    function esc(s){return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}
    function linkify(s){return esc(s).replace(/(https?:\\/\\/[^\\s]+)/g,'<a href="$1" target="_blank">$1</a>');}
    async function send(){
      const text = msg.value.trim();
      if(!text) return;
      msg.value = '';
      const res = await fetch('/api/simulate', {
        method:'POST',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({platform:platform.value, platform_user_id:uid.value.trim(), text})
      });
      const data = await res.json();
      const div = document.createElement('div');
      div.className = 'entry';
      div.innerHTML = `<div class="u">[${esc(platform.value.toUpperCase())} · ${esc(uid.value)}] ${esc(text)}</div><div class="b">${linkify(data.reply || JSON.stringify(data))}</div>`;
      log.appendChild(div);
      log.scrollTop = log.scrollHeight;
    }
    document.getElementById('send').onclick = send;
    msg.addEventListener('keydown', e => { if((e.ctrlKey||e.metaKey)&&e.key==='Enter') send(); });
    document.querySelectorAll('.chip').forEach(b => b.onclick = () => { msg.value = b.dataset.cmd; msg.focus(); });
  </script>
</body>
</html>"""
        )

    return app

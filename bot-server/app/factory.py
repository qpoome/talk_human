from __future__ import annotations

import logging
from collections.abc import Generator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from .adapters.delivery import PrivateDelivery
from .adapters.incoming import omit_credential_urls
from .adapters.line import create_line_router
from .adapters.messenger import create_messenger_router
from .adapters.slack import create_slack_router
from .adapters.telegram import create_telegram_router
from .config import Settings, get_settings
from .core.engine import HybridEngine
from .core.skills import SkillLoader
from .database import build_engine, build_session_factory, get_db_generator, init_tables
from .schemas import SimulateRequest, SimulateResponse
from .services import config_service
from .services.command_router import BotCommandRouter
from .web.admin import create_admin_router
from .core.i18n import ZH, resolve_locale, using_locale
from .web.language import render_static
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
        for name in ("httpx", "uvicorn.access"):
            logging.getLogger(name).addFilter(omit_credential_urls)
        init_tables(db_engine)
        # Hydrate persisted platform and AI model settings from the database on startup
        with session_factory() as db:
            config_service.apply_db_settings_to_runtime(db, settings)
        yield
        db_engine.dispose()

    app = FastAPI(
        title="talk-human Bot Server",
        description="Talk Human · LINE, Slack, Telegram and Messenger bot with cross-platform accounts, groups and conversation history",
        version="0.1.0",
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def localize(request: Request, call_next):
        selected = resolve_locale(request.query_params.get("lang", ""))
        saved = resolve_locale(request.cookies.get("talk_human_locale", ""))
        browser = request.headers.get("accept-language", "").split(",")[0].split(";")[0]
        with using_locale(selected or saved or resolve_locale(browser) or ZH):
            response = await call_next(request)
        if selected:
            response.set_cookie("talk_human_locale", selected, max_age=365 * 86400, samesite="lax")
        return response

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

    # User Portal + Local Admin Console + platform webhooks / OAuth
    app.include_router(create_portal_router(settings, get_db))
    app.include_router(create_admin_router(settings, ai_engine, get_db))
    app.include_router(create_line_router(settings, command_router, get_db))
    app.include_router(create_slack_router(settings, command_router, get_db, session_factory))
    app.include_router(create_telegram_router(settings, command_router, session_factory))
    app.include_router(create_messenger_router(settings, command_router, session_factory))

    # Local Bot Simulator (for testing without external webhooks)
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
            render_static("""<!doctype html>
<html lang="[[language]]">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Bot [[simTitle]]</title>
  <style>
    body { margin:0; background:#0b0e14; color:#f1f5f9; font-family:'Inter','Noto Sans TC',system-ui,sans-serif; padding:24px 16px; }
    .box { max-width:860px; margin:0 auto; background:#151b28; border:1px solid rgba(148,163,184,0.2); border-radius:16px; padding:20px; }
    .row { display:flex; gap:10px; flex-wrap:wrap; margin-bottom:12px; }
    select, input, textarea { background:#0e131d; color:#f1f5f9; border:1px solid rgba(148,163,184,0.25); border-radius:8px; padding:9px 11px; font-size:14px; }
    textarea { box-sizing:border-box; width:100%; min-height:74px; }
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
  [[switcher]]
  <div class="box">
    <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
      <h2 style="margin:0;">🧪 Talk Human · Bot [[sim]]</h2>
      <a href="/auth">[[auth]] →</a>
    </div>
    <div class="row">
      <select id="platform">
        <option value="line">LINE</option>
        <option value="slack">Slack</option>
        <option value="telegram">Telegram</option>
        <option value="messenger">Messenger</option>
      </select>
      <input id="uid" value="U_line_alice_001" placeholder="[[platform]] User ID" style="flex:1;min-width:160px;" />
      <button type="button" class="chip" data-actor="alice">Alice</button>
      <button type="button" class="chip" data-actor="bob">Bob</button>
    </div>
    <div class="chips">
      <button type="button" class="chip" data-cmd="/lang en">/lang en</button>
      <button type="button" class="chip" data-cmd="/lang zh-TW">/lang zh-TW</button>
      <button type="button" class="chip" data-cmd="/roast --en one last game">/roast --en</button>
      <button type="button" class="chip" data-cmd="/roast --zh one last game">/roast --zh</button>
      <button type="button" class="chip" data-cmd="/peace [[peaceLine]]">/peace</button>
      <button type="button" class="chip" data-cmd="/popcorn [[popcornLine]]">/popcorn</button>
      <button type="button" class="chip" data-cmd="/office [[officeLine]]">/office</button>
      <button type="button" class="chip" data-cmd="/culture [[cultureLine]]">/culture</button>
      <button type="button" class="chip" data-cmd="/today">/today</button>
      <button type="button" class="chip" data-cmd="/login">/login</button>
      <button type="button" class="chip" data-cmd="/pair">/pair</button>
      <button type="button" class="chip" data-cmd="/pair invite">/pair invite</button>
      <button type="button" class="chip" data-cmd="/relay [[dinner]]">/relay [[food]]</button>
      <button type="button" class="chip" data-cmd="/whoami">/whoami</button>
      <button type="button" class="chip" data-cmd="/group create [[office]] workplace">/group create [[office]] workplace</button>
      <button type="button" class="chip" data-cmd="/group list">/group list</button>
      <button type="button" class="chip" data-cmd="/message [[ask]]">/message [[alex]] …</button>
      <button type="button" class="chip" data-cmd="/me [[reply]]">/me [[alex]] …</button>
      <button type="button" class="chip" data-cmd="/history [[alex]]">/history [[alex]]</button>
    </div>
    <div id="log"></div>
    <textarea id="msg" placeholder="[[placeholder]]"></textarea>
    <div style="margin-top:8px;display:flex;justify-content:flex-end;">
      <button id="send">[[send]]</button>
    </div>
  </div>
  <script>
    const log = document.getElementById('log');
    const msg = document.getElementById('msg');
    const platform = document.getElementById('platform');
    const uid = document.getElementById('uid');
    function selectDemo(name) { uid.value = `U_${platform.value}_${name}_001`; }
    document.querySelectorAll('[data-actor]').forEach(b => b.onclick = () => selectDemo(b.dataset.actor));
    platform.onchange = () => {
      const demo = uid.value.match(/^U_[a-z]+_(alice|bob)_001$/);
      if (demo) selectDemo(demo[1]);
    };
    function esc(s){return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}
    function linkify(s){return esc(s).replace(/(https?:\\/\\/[^\\s]+)/g,'<a href="$1" target="_blank">$1</a>');}
    async function send(){
      const text = msg.value.trim();
      if(!text) return;
      msg.value = '';
      const source = platform.value, sender = uid.value.trim();
      const res = await fetch('/api/simulate', {
        method:'POST',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({platform:source, platform_user_id:sender, text})
      });
      const data = await res.json();
      const div = document.createElement('div');
      div.className = 'entry';
      div.innerHTML = `<div class="u">[${esc(source.toUpperCase())} · ${esc(sender)}] ${esc(text)}</div><div class="b">${linkify(data.reply || JSON.stringify(data))}</div>`;
      log.appendChild(div);
      log.scrollTop = log.scrollHeight;
    }
    document.getElementById('send').onclick = send;
    msg.addEventListener('keydown', e => { if((e.ctrlKey||e.metaKey)&&e.key==='Enter') send(); });
    document.querySelectorAll('[data-cmd]').forEach(b => b.onclick = () => { msg.value = b.dataset.cmd; msg.focus(); });
  </script>
</body>
</html>""")
        )

    return app

from __future__ import annotations

import html
import json
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..adapters.telegram import register_webhook
from ..core.i18n import current_locale, tr
from .language import language_links, render_static
from ..config import Settings
from ..core.engine import HybridEngine
from ..core.security import sign_session_cookie, verify_session_cookie
from ..models import Group, GroupMember, MessageTurn, PlatformIdentity, User
from ..core.catalog import MODE_OPTIONS, MODES
from ..services import auth_service, config_service, group_service, relay_service

ADMIN_COOKIE = "subtext_admin_session"
ADMIN_SUBJECT = "__local_admin__"


class AdminSettingsPayload(BaseModel):
    updates: dict[str, Any]
    clear_secrets: list[str] = []


class TelegramWebhookPayload(BaseModel):
    url: str


class AdminCreateGroupPayload(BaseModel):
    name: str
    default_mode: str = "auto"
    owner_user_id: str


class AdminUpdateGroupPayload(BaseModel):
    name: str | None = None
    default_mode: str | None = None


class AdminPasswordPayload(BaseModel):
    current_password: str
    new_password: str


def _esc(val: str | None) -> str:
    return html.escape(val or "", quote=True)


def create_admin_router(
    settings: Settings,
    engine: HybridEngine,
    get_db,
) -> APIRouter:
    router = APIRouter(prefix="/admin", tags=["admin"])

    def is_admin(request: Request) -> bool:
        subject = verify_session_cookie(request.cookies.get(ADMIN_COOKIE), settings.secret_key)
        return subject == ADMIN_SUBJECT

    def require_admin(request: Request) -> None:
        if not is_admin(request):
            raise HTTPException(status_code=401, detail="Admin authentication required")

    @router.get("/login", response_class=HTMLResponse)
    def admin_login_page(request: Request, err: str | None = None) -> HTMLResponse:
        if is_admin(request):
            return RedirectResponse(url="/admin", status_code=302)  # type: ignore[return-value]
        err_html = f'<div class="err">{_esc(err)}</div>' if err else ""
        return HTMLResponse(
            f"""<!doctype html>
<html lang="{current_locale()}">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{tr('web.adminTitle')}</title>
  <style>
    body {{
      margin:0; min-height:100vh; display:grid; place-items:center; padding:20px;
      background:radial-gradient(circle at top left, #1c243c, #0b0e14 60%);
      color:#f1f5f9; font-family:'Inter','Noto Sans TC',system-ui,sans-serif;
    }}
    .card {{
      width:min(420px, 100%); background:#141a27; border:1px solid rgba(148,163,184,0.2);
      border-radius:16px; padding:26px; box-shadow:0 18px 40px rgba(0,0,0,0.45);
    }}
    h1 {{ margin:0 0 8px; font-size:20px; }}
    p {{ margin:0 0 16px; font-size:13.5px; color:#94a3b8; line-height:1.6; }}
    label {{ display:block; font-size:12px; color:#94a3b8; margin-bottom:6px; }}
    input {{
      width:100%; padding:10px 12px; border-radius:9px; border:1px solid rgba(148,163,184,0.25);
      background:#0d121c; color:#f1f5f9; font-size:14px; box-sizing:border-box;
    }}
    button {{
      width:100%; margin-top:14px; padding:10px; border:none; border-radius:9px;
      background:#6366f1; color:#fff; font-size:14px; font-weight:600; cursor:pointer;
    }}
    .err {{
      background:rgba(248,113,113,0.14); border:1px solid rgba(248,113,113,0.4);
      color:#fecaca; padding:10px 12px; border-radius:9px; font-size:13px; margin-bottom:14px;
    }}
    .links {{ margin-top:16px; text-align:center; font-size:12.5px; color:#64748b; }}
    .links a {{ color:#38bdf8; text-decoration:none; }}
  </style>
</head>
<body>
  {language_links()}
  <div class="card">
    <h1>🛠️ {tr('web.local')}</h1>
    <p>{tr('web.manageAdmin')}</p>
    {err_html}
    <form method="post" action="/admin/login">
      <label for="password">{tr('web.adminPassword')} <code>.env</code> {tr('web.from')} <code>ADMIN_PASSWORD</code>{tr('web.adminMinimum')}</label>
      <input id="password" name="password" type="password" required autofocus placeholder="{tr('web.adminHint')}" />
      <button type="submit">{tr('web.enterAdmin')}</button>
    </form>
    <div class="links">
      <a href="/portal">← {tr('web.back')}</a>
    </div>
  </div>
</body>
</html>"""
        )

    @router.post("/login")
    def admin_login_submit(
        request: Request,
        password: str = Form(...),
        db: Session = Depends(get_db),
    ) -> RedirectResponse:
        if not config_service.verify_admin_password(db, settings, password):
            return RedirectResponse(
                url=f"/admin/login?{urlencode({'err': tr('web.badAdmin')})}", status_code=303
            )
        is_https = (
            request.url.scheme == "https"
            or request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower() == "https"
        )
        resp = RedirectResponse(url="/admin", status_code=303)
        resp.set_cookie(
            ADMIN_COOKIE,
            sign_session_cookie(ADMIN_SUBJECT, settings.secret_key, ttl_seconds=86400 * 3),
            httponly=True,
            secure=is_https,
            samesite="lax",
            max_age=86400 * 3,
        )
        return resp

    @router.post("/logout")
    def admin_logout() -> RedirectResponse:
        resp = RedirectResponse(url="/admin/login", status_code=303)
        resp.delete_cookie(ADMIN_COOKIE)
        return resp

    @router.get("", response_class=HTMLResponse)
    def admin_dashboard(request: Request) -> HTMLResponse:
        if not is_admin(request):
            return RedirectResponse(url="/admin/login", status_code=302)  # type: ignore[return-value]
        return HTMLResponse(render_static(_ADMIN_DASHBOARD_HTML).replace("__OPTIONS__", MODE_OPTIONS).replace("__MODES__", json.dumps(MODES)))

    # ---------- Admin JSON APIs ----------
    @router.get("/api/overview", dependencies=[Depends(require_admin)])
    def api_overview(db: Session = Depends(get_db)) -> dict[str, Any]:
        users = list(db.scalars(select(User).order_by(User.created_at.desc())).all())
        identities = list(db.scalars(select(PlatformIdentity)).all())
        groups = list(db.scalars(select(Group).order_by(Group.created_at.desc())).all())
        members = list(db.scalars(select(GroupMember)).all())

        total_turns = int(db.scalar(select(func.count(MessageTurn.id))) or 0)

        # Only aggregate counts belong on the admin dashboard.
        group_turn_counts = dict(db.execute(
            select(MessageTurn.group_id, func.count(MessageTurn.id)).group_by(MessageTurn.group_id)
        ).all())

        user_map = {u.id: u for u in users}
        group_map = {g.id: g for g in groups}

        ids_by_user: dict[str, list[dict[str, Any]]] = {}
        platform_counts: dict[str, int] = {}
        for ident in identities:
            platform_counts[ident.platform] = platform_counts.get(ident.platform, 0) + 1
            ids_by_user.setdefault(ident.user_id, []).append(
                {
                    "id": ident.id,
                    "platform": ident.platform,
                    "platform_user_id": ident.platform_user_id,
                    "platform_display_name": ident.platform_display_name,
                    "linked_at": ident.linked_at.isoformat(),
                }
            )

        members_by_group: dict[str, list[dict[str, Any]]] = {}
        groups_by_user: dict[str, list[dict[str, Any]]] = {}
        for m in members:
            u = user_map.get(m.user_id)
            g = group_map.get(m.group_id)
            if u:
                members_by_group.setdefault(m.group_id, []).append(
                    {
                        "user_id": u.id,
                        "username": u.username,
                        "display_name": u.display_name,
                        "role": m.role,
                        "platforms": [i["platform"] for i in ids_by_user.get(u.id, [])],
                    }
                )
            if g:
                groups_by_user.setdefault(m.user_id, []).append(
                    {"id": g.id, "name": g.name, "role": m.role}
                )

        users_out = [
            {
                "id": u.id,
                "username": u.username,
                "display_name": u.display_name,
                "active_group_id": u.active_group_id,
                "active_group_name": group_map[u.active_group_id].name
                if u.active_group_id and u.active_group_id in group_map
                else None,
                "identities": ids_by_user.get(u.id, []),
                "groups": groups_by_user.get(u.id, []),
                "created_at": u.created_at.isoformat(),
            }
            for u in users
        ]

        groups_out = [
            {
                "id": g.id,
                "name": g.name,
                "default_mode": g.default_mode,
                "owner_user_id": g.owner_user_id,
                "owner_name": user_map[g.owner_user_id].display_name
                if g.owner_user_id in user_map
                else g.owner_user_id,
                "members": members_by_group.get(g.id, []),
                "total_turns": group_turn_counts.get(g.id, 0),
                "created_at": g.created_at.isoformat(),
            }
            for g in groups
        ]

        return {
            "stats": {
                "total_users": len(users),
                "total_identities": len(identities),
                "platform_counts": platform_counts,
                "total_groups": len(groups),
                "total_turns": total_turns,
                "ai_provider": settings.ai_provider,
                "memory_window_size": settings.memory_window_size,
            },
            "users": users_out,
            "groups": groups_out,
        }

    @router.delete("/api/users/{user_id}/identities/{identity_id}", dependencies=[Depends(require_admin)])
    def api_unlink_identity(user_id: str, identity_id: int, db: Session = Depends(get_db)) -> dict[str, bool]:
        ident = db.get(PlatformIdentity, identity_id)
        if not ident or ident.user_id != user_id:
            raise HTTPException(status_code=404, detail=tr("web.identityMissing"))
        auth_service.unlink_platform_identity(db, ident.platform, ident.platform_user_id)
        return {"ok": True}

    @router.delete("/api/users/{user_id}", dependencies=[Depends(require_admin)])
    def api_delete_user(user_id: str, db: Session = Depends(get_db)) -> dict[str, bool]:
        user = db.get(User, user_id)
        if not user:
            raise HTTPException(status_code=404, detail=tr("web.userMissing"))
        relay_service.leave(db, user.id)
        db.delete(user)
        db.commit()
        return {"ok": True}

    @router.post("/api/groups", dependencies=[Depends(require_admin)])
    def api_create_group(payload: AdminCreateGroupPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
        owner = db.get(User, payload.owner_user_id)
        if not owner:
            raise HTTPException(status_code=404, detail=tr("web.ownerMissing"))
        try:
            group = group_service.create_group(
                db, owner, name=payload.name, default_mode=payload.default_mode
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "id": group.id, "name": group.name, "default_mode": group.default_mode}

    @router.patch("/api/groups/{group_id}", dependencies=[Depends(require_admin)])
    def api_update_group(
        group_id: str,
        payload: AdminUpdateGroupPayload,
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        group = db.get(Group, group_id)
        if not group:
            raise HTTPException(status_code=404, detail=tr("web.missing"))
        if payload.name is not None and payload.name.strip():
            group.name = payload.name.strip()[:80]
        if payload.default_mode is not None:
            mode = payload.default_mode.strip().lower()
            if mode not in MODES:
                raise HTTPException(status_code=400, detail=tr("web.invalidMode"))
            group.default_mode = mode
        db.commit()
        return {"ok": True, "id": group.id, "name": group.name, "default_mode": group.default_mode}

    @router.delete("/api/groups/{group_id}/members/{user_id}", dependencies=[Depends(require_admin)])
    def api_remove_group_member(group_id: str, user_id: str, db: Session = Depends(get_db)) -> dict[str, bool]:
        member = db.scalar(
            select(GroupMember).where(
                GroupMember.group_id == group_id, GroupMember.user_id == user_id
            )
        )
        if not member:
            raise HTTPException(status_code=404, detail=tr("web.notMember"))
        db.delete(member)
        user = db.get(User, user_id)
        if user and user.active_group_id == group_id:
            user.active_group_id = None
        db.commit()
        return {"ok": True}

    @router.delete("/api/groups/{group_id}", dependencies=[Depends(require_admin)])
    def api_delete_group(group_id: str, db: Session = Depends(get_db)) -> dict[str, bool]:
        group = db.get(Group, group_id)
        if not group:
            raise HTTPException(status_code=404, detail=tr("web.missing"))
        # Clear active_group_id references cleanly before deletion
        affected_users = list(db.scalars(select(User).where(User.active_group_id == group_id)).all())
        for u in affected_users:
            u.active_group_id = None
        db.delete(group)
        db.commit()
        return {"ok": True}

    @router.get("/api/settings", dependencies=[Depends(require_admin)])
    def api_get_settings() -> dict[str, Any]:
        return config_service.get_admin_settings_view(settings)

    @router.put("/api/settings", dependencies=[Depends(require_admin)])
    def api_put_settings(
        payload: AdminSettingsPayload,
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        try:
            updated = config_service.update_runtime_settings(
                db, settings, payload.updates, clear_secrets=payload.clear_secrets
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "settings": updated}

    @router.post("/api/settings/telegram/webhook", dependencies=[Depends(require_admin)])
    async def api_register_telegram(payload: TelegramWebhookPayload) -> dict[str, bool]:
        if not await register_webhook(settings, payload.url):
            raise HTTPException(status_code=400, detail=tr("web.telegramFailed"))
        return {"ok": True}

    @router.post("/api/settings/test-ai", dependencies=[Depends(require_admin)])
    async def api_test_ai() -> dict[str, Any]:
        sample = tr("web.testMessage")
        try:
            output = await engine.analyze(
                context_prompt=f"## {tr('web.test')}\n{sample}",
                latest_message=sample,
                requested_mode="workplace",
                window_turns_used=0,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"{tr('web.testError')}{exc}") from exc
        return {
            "ok": True,
            "provider": output.provider,
            "model_label": output.model_label,
            "latency_ms": output.latency_ms,
            "truth": output.briefing.truth,
        }

    @router.post("/api/password", dependencies=[Depends(require_admin)])
    def api_change_password(
        payload: AdminPasswordPayload,
        db: Session = Depends(get_db),
    ) -> dict[str, bool]:
        if not config_service.verify_admin_password(db, settings, payload.current_password):
            raise HTTPException(status_code=400, detail=tr("web.currentWrong"))
        try:
            config_service.set_admin_password(db, payload.new_password)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True}

    return router


_ADMIN_DASHBOARD_HTML = """<!doctype html>
<html lang="[[language]]">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>[[adminPage]]</title>
  <style>
    :root {
      --bg:#0a0d13; --panel:#131926; --card:#182032; --input:#0e131e;
      --border:rgba(148,163,184,0.18); --text:#f1f5f9; --muted:#94a3b8;
      --accent:#6366f1; --sky:#38bdf8; --ok:#34d399; --warn:#fbbf24; --err:#f87171;
    }
    * { box-sizing:border-box; }
    body {
      margin:0; min-height:100vh; background:radial-gradient(circle at top left, #171f34, var(--bg) 52%);
      color:var(--text); font-family:'Inter','Noto Sans TC','Microsoft JhengHei',system-ui,sans-serif;
    }
    .shell { max-width:1320px; margin:0 auto; padding:20px 18px 48px; display:flex; flex-direction:column; gap:18px; }
    .topbar {
      display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:12px;
      background:var(--panel); border:1px solid var(--border); border-radius:16px; padding:14px 18px;
    }
    .brand h1 { margin:0; font-size:18px; }
    .brand p { margin:2px 0 0; font-size:12px; color:var(--muted); }
    .nav-actions { display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
    .btn {
      border:1px solid var(--border); background:rgba(148,163,184,0.1); color:var(--text);
      padding:7px 13px; border-radius:9px; font-size:13px; font-weight:600; cursor:pointer; text-decoration:none;
    }
    .btn:hover { background:rgba(148,163,184,0.2); }
    .btn-primary { background:var(--accent); border-color:transparent; color:#fff; }
    .btn-primary:hover { filter:brightness(1.08); background:var(--accent); }
    .btn-danger { background:rgba(248,113,113,0.14); border-color:rgba(248,113,113,0.35); color:#fecaca; }
    .btn-sm { padding:4px 9px; font-size:12px; border-radius:7px; }

    .kpi-grid { display:grid; grid-template-columns:repeat(auto-fit, minmax(190px, 1fr)); gap:12px; }
    .kpi {
      background:var(--panel); border:1px solid var(--border); border-radius:14px; padding:15px 16px;
    }
    .kpi-label { font-size:12px; color:var(--muted); }
    .kpi-val { font-size:26px; font-weight:700; margin-top:4px; }
    .kpi-sub { font-size:11.5px; color:var(--muted); margin-top:3px; }

    .tabs {
      display:flex; gap:8px; flex-wrap:wrap; background:var(--panel);
      border:1px solid var(--border); border-radius:14px; padding:8px;
    }
    .tab {
      border:none; background:transparent; color:var(--muted); padding:9px 15px;
      border-radius:10px; font-size:13.5px; font-weight:600; cursor:pointer;
    }
    .tab.active { background:var(--accent); color:#fff; }

    .section { display:none; flex-direction:column; gap:16px; }
    .section.active { display:flex; }

    .panel {
      background:var(--panel); border:1px solid var(--border); border-radius:16px; padding:18px;
    }
    .panel-head {
      display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:10px;
      margin-bottom:14px;
    }
    .panel-head h2 { margin:0; font-size:16px; }

    .table-wrap { overflow-x:auto; }
    table { width:100%; border-collapse:collapse; font-size:13.5px; }
    th, td { text-align:left; padding:10px 10px; border-bottom:1px solid var(--border); vertical-align:top; }
    th { font-size:12px; color:var(--muted); font-weight:600; white-space:nowrap; }
    tr:hover td { background:rgba(255,255,255,0.02); }

    .badge {
      display:inline-flex; align-items:center; gap:5px; padding:2px 8px; border-radius:999px;
      font-size:11.5px; font-weight:600; margin:2px 4px 2px 0;
      background:rgba(148,163,184,0.14); color:#e2e8f0;
    }
    .badge.line { background:rgba(6,199,85,0.18); color:#86efac; border:1px solid rgba(6,199,85,0.35); }
    .badge.slack { background:rgba(192,132,252,0.18); color:#e9d5ff; border:1px solid rgba(192,132,252,0.35); }
    .badge.telegram { background:#12344a; color:#7dd3fc; }
    .badge.messenger { background:#282953; color:#c4b5fd; }
    .badge.ok { background:rgba(52,211,153,0.15); color:#6ee7b7; }
    .badge.warn { background:rgba(251,191,36,0.15); color:#fde68a; }
    .badge button {
      background:none; border:none; color:inherit; cursor:pointer; padding:0 0 0 3px; font-weight:700;
    }

    .grid2 { display:grid; grid-template-columns:repeat(auto-fit, minmax(min(340px,100%), 1fr)); gap:16px; }
    .field { margin-bottom:12px; }
    .field label {
      display:flex; justify-content:space-between; align-items:center;
      font-size:12.5px; color:var(--muted); margin-bottom:5px;
    }
    input[type="text"], input[type="password"], input[type="number"], select {
      width:100%; background:var(--input); border:1px solid var(--border);
      color:var(--text); border-radius:9px; padding:9px 11px; font-size:13.5px;
    }
    code {
      background:rgba(148,163,184,0.14); padding:2px 6px; border-radius:6px;
      font-family:ui-monospace, Consolas, monospace; font-size:12px;
    }
    .url-box {
      display:flex; justify-content:space-between; align-items:center; gap:8px;
      background:var(--input); border:1px dashed var(--border); border-radius:9px;
      padding:8px 10px; font-size:12px; margin-bottom:10px; word-break:break-all;
    }
    .toast {
      position:fixed; right:20px; bottom:20px; z-index:99; padding:12px 16px; border-radius:11px;
      background:#1e293b; border:1px solid var(--accent); color:#fff; font-size:13.5px;
      box-shadow:0 12px 28px rgba(0,0,0,0.45); display:none; max-width:420px;
    }
    .toast.err { border-color:var(--err); background:#3b161b; }
    .muted { color:var(--muted); font-size:12.5px; }
    .inline-form { display:flex; gap:8px; flex-wrap:wrap; align-items:center; }
  </style>
</head>
<body>
  [[switcher]]
  <div class="shell">
    <header class="topbar">
      <div class="brand">
        <h1>🛠️ [[dashboard]]</h1>
        <p>[[overview]]</p>
      </div>
      <div class="nav-actions">
        <button class="btn" id="btn-refresh">🔄 [[refresh]]</button>
        <a class="btn" href="/portal">🌐 [[account]]</a>
        <a class="btn" href="/simulator">🧪 Bot [[simulator]]</a>
        <form method="post" action="/admin/logout" style="margin:0;">
          <button type="submit" class="btn btn-danger">[[signOutAdmin]]</button>
        </form>
      </div>
    </header>

    <div class="kpi-grid" id="kpi-grid"></div>

    <nav class="tabs">
      <button class="tab active" data-tab="users">👥 [[users]]</button>
      <button class="tab" data-tab="groups">🏷️ [[groupTab]]</button>
      <button class="tab" data-tab="channels">🔌 [[channels]]</button>
      <button class="tab" data-tab="models">🧠 AI [[modelTab]]</button>
    </nav>

    <!-- Tab 1: Users -->
    <section class="section active" id="tab-users">
      <div class="panel">
        <div class="panel-head">
          <h2>[[registeredUsers]]</h2>
          <input type="text" id="user-search" placeholder="[[search]][[platform]] ID…" style="max-width:280px;" />
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>[[user]]</th>
                <th>[[platforms]]</th>
                <th>[[activeGroup]]</th>
                <th>[[memberships]]</th>
                <th>[[since]]</th>
                <th>[[actions]]</th>
              </tr>
            </thead>
            <tbody id="users-tbody"></tbody>
          </table>
        </div>
      </div>
    </section>

    <!-- Tab 2: Groups -->
    <section class="section" id="tab-groups">
      <div class="panel">
        <div class="panel-head">
          <h2>[[newGroup]]</h2>
        </div>
        <form id="admin-create-group-form" class="inline-form">
          <input type="text" id="new-group-name" required placeholder="[[groupPlaceholder]]" style="max-width:220px;" />
          <select id="new-group-mode" style="max-width:190px;">
            __OPTIONS__
          </select>
          <select id="new-group-owner" style="max-width:220px;"></select>
          <button type="submit" class="btn btn-primary">＋ [[makeGroup]]</button>
        </form>
      </div>

      <div class="panel">
        <div class="panel-head">
          <h2>[[allGroups]]</h2>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>[[groupName]] / ID</th>
                <th>[[defaultMode]]</th>
                <th>[[removable]]</th>
                <th>[[turns]]</th>
                <th>[[actions]]</th>
              </tr>
            </thead>
            <tbody id="groups-tbody"></tbody>
          </table>
        </div>
      </div>
    </section>

    <!-- Tab 3: Channel settings -->
    <section class="section" id="tab-channels">
      <div class="panel">
        <div class="panel-head">
          <h2>🌐 [[server]]</h2>
        </div>
        <div class="grid2">
          <div class="field">
            <label>APP_BASE_URL (Webhook [[webhooks]]</label>
            <input type="text" id="cfg-app-base-url" placeholder="http://127.0.0.1:8000 [[or]] https://your-domain.ngrok-free.app" />
          </div>
          <div class="field">
            <label>[[localSim]]</label>
            <select id="cfg-enable-simulator" disabled title="[[simHint]]">
              <option value="true">[[on]]</option>
              <option value="false">[[off]]</option>
            </select>
          </div>
        </div>
      </div>

      <div class="grid2">
        <div class="panel">
          <div class="panel-head">
            <h2>💬 LINE Bot &amp; LINE Login [[settings]]</h2>
            <span class="badge line" id="line-status-badge">[[checking]]</span>
          </div>
          <div class="url-box"><span>Webhook: <code id="url-line-webhook"></code></span><button type="button" class="btn btn-sm" data-copy-target="url-line-webhook">[[copy]]</button></div>
          <div class="url-box"><span>OAuth Callback: <code id="url-line-oauth"></code></span><button type="button" class="btn btn-sm" data-copy-target="url-line-oauth">[[copy]]</button></div>

          <div class="field">
            <label><span>LINE Channel Secret (Messaging API)</span><span id="mask-line_channel_secret" class="muted"></span></label>
            <input type="password" id="cfg-line_channel_secret" placeholder="[[keep]]" autocomplete="off" />
          </div>
          <div class="field">
            <label><span>LINE Channel Access Token</span><span id="mask-line_channel_access_token" class="muted"></span></label>
            <input type="password" id="cfg-line_channel_access_token" placeholder="[[keep]]" autocomplete="off" />
          </div>
          <div class="field">
            <label><span>LINE Login Channel ID[[optional]]</span></label>
            <input type="text" id="cfg-line_login_channel_id" placeholder="[[example]] 2001234567" />
          </div>
          <div class="field">
            <label><span>LINE Login Channel Secret</span><span id="mask-line_login_channel_secret" class="muted"></span></label>
            <input type="password" id="cfg-line_login_channel_secret" placeholder="[[keep]]" autocomplete="off" />
          </div>
        </div>

        <div class="panel">
          <div class="panel-head">
            <h2>⚡ Slack App &amp; OAuth [[settings]]</h2>
            <span class="badge slack" id="slack-status-badge">[[checking]]</span>
          </div>
          <div class="url-box"><span>Events API: <code id="url-slack-events"></code></span><button type="button" class="btn btn-sm" data-copy-target="url-slack-events">[[copy]]</button></div>
          <div class="url-box"><span>Slash Commands: <code id="url-slack-cmd"></code></span><button type="button" class="btn btn-sm" data-copy-target="url-slack-cmd">[[copy]]</button></div>
          <div class="url-box"><span>OAuth Callback: <code id="url-slack-oauth"></code></span><button type="button" class="btn btn-sm" data-copy-target="url-slack-oauth">[[copy]]</button></div>

          <div class="field">
            <label><span>Slack Signing Secret</span><span id="mask-slack_signing_secret" class="muted"></span></label>
            <input type="password" id="cfg-slack_signing_secret" placeholder="[[keep]]" autocomplete="off" />
          </div>
          <div class="field">
            <label><span>Slack Bot Token (xoxb-...)</span><span id="mask-slack_bot_token" class="muted"></span></label>
            <input type="password" id="cfg-slack_bot_token" placeholder="[[keep]]" autocomplete="off" />
          </div>
          <div class="field">
            <label><span>Slack Client ID[[optional]]</span></label>
            <input type="text" id="cfg-slack_client_id" placeholder="Slack App Client ID" />
          </div>
          <div class="field">
            <label><span>Slack Client Secret</span><span id="mask-slack_client_secret" class="muted"></span></label>
            <input type="password" id="cfg-slack_client_secret" placeholder="[[keep]]" autocomplete="off" />
          </div>
        </div>

        <div class="panel">
          <div class="panel-head">
            <h2>Telegram Bot [[settings]]</h2>
            <span class="badge telegram" id="telegram-status-badge">[[checking]]</span>
          </div>
          <div class="url-box"><span>Webhook: <code id="url-telegram-webhook"></code></span><button type="button" class="btn btn-sm" data-copy-target="url-telegram-webhook">[[copy]]</button></div>
          <div class="field">
            <label for="cfg-telegram_bot_username"><span>Bot Username</span></label>
            <input type="text" id="cfg-telegram_bot_username" placeholder="TalkHumanBot" autocomplete="off" />
          </div>
          <div class="field">
            <label for="cfg-telegram_bot_token"><span>Bot Token</span><span id="mask-telegram_bot_token" class="muted"></span></label>
            <input type="password" id="cfg-telegram_bot_token" placeholder="[[keep]]" autocomplete="off" />
          </div>
          <div class="field">
            <label for="cfg-telegram_webhook_secret"><span>Webhook Secret</span><span id="mask-telegram_webhook_secret" class="muted"></span></label>
            <input type="password" id="cfg-telegram_webhook_secret" placeholder="[[keep]]" autocomplete="off" />
          </div>
          <p class="muted">[[telegramHint]]</p>
          <button type="button" class="btn btn-sm" id="btn-register-telegram">[[registerTelegram]]</button>
        </div>

        <div class="panel">
          <div class="panel-head">
            <h2>Facebook Messenger [[settings]]</h2>
            <span class="badge messenger" id="messenger-status-badge">[[checking]]</span>
          </div>
          <div class="url-box"><span>Webhook: <code id="url-messenger-webhook"></code></span><button type="button" class="btn btn-sm" data-copy-target="url-messenger-webhook">[[copy]]</button></div>
          <div class="field">
            <label for="cfg-messenger_page_id"><span>Page ID</span></label>
            <input type="text" id="cfg-messenger_page_id" placeholder="[[example]] 123456789" autocomplete="off" />
          </div>
          <div class="field">
            <label for="cfg-messenger_page_access_token"><span>Page Access Token</span><span id="mask-messenger_page_access_token" class="muted"></span></label>
            <input type="password" id="cfg-messenger_page_access_token" placeholder="[[keep]]" autocomplete="off" />
          </div>
          <div class="field">
            <label for="cfg-messenger_app_secret"><span>App Secret</span><span id="mask-messenger_app_secret" class="muted"></span></label>
            <input type="password" id="cfg-messenger_app_secret" placeholder="[[keep]]" autocomplete="off" />
          </div>
          <div class="field">
            <label for="cfg-messenger_verify_token"><span>Verify Token</span><span id="mask-messenger_verify_token" class="muted"></span></label>
            <input type="password" id="cfg-messenger_verify_token" placeholder="[[keep]]" autocomplete="off" />
          </div>
          <p class="muted">[[messengerHint]]</p>
        </div>
      </div>

      <div style="display:flex; justify-content:flex-end;">
        <button type="button" class="btn btn-primary" id="btn-save-channels">💾 [[saveConnections]]</button>
      </div>
    </section>

    <!-- Tab 4: Model & Security Settings -->
    <section class="section" id="tab-models">
      <div class="grid2">
        <div class="panel">
          <div class="panel-head">
            <h2>🧠 [[engineWindow]]</h2>
            <button type="button" class="btn btn-sm" id="btn-test-ai">🧪 [[testEngine]]</button>
          </div>
          <div class="field">
            <label>[[provider]] (AI_PROVIDER)</label>
            <select id="cfg-ai_provider">
              <option value="demo">demo[[offline]] API Key)</option>
              <option value="gemini">gemini (Google Gemini Flash [[cloud]] API)</option>
              <option value="groq">groq (Groq [[fast]] API)</option>
            </select>
          </div>
          <div class="field">
            <label>[[window]]</label>
            <input type="number" id="cfg-memory_window_size" min="5" max="10" value="8" />
          </div>
          <hr style="border:none;border-top:1px solid var(--border);margin:14px 0;" />
          <div class="field">
            <label><span>Gemini API Key</span><span id="mask-gemini_api_key" class="muted"></span></label>
            <input type="password" id="cfg-gemini_api_key" placeholder="AIza...[[unchanged]]" autocomplete="off" />
          </div>
          <div class="field">
            <label>Gemini [[model]]</label>
            <input type="text" id="cfg-gemini_model" list="gemini-model-list" />
            <datalist id="gemini-model-list">
              <option value="gemini-3.5-flash-lite"></option>
              <option value="gemini-3.6-flash"></option>
              <option value="gemini-4-hydrogen"></option>
            </datalist>
          </div>
          <hr style="border:none;border-top:1px solid var(--border);margin:14px 0;" />
          <div class="field">
            <label><span>Groq API Key</span><span id="mask-groq_api_key" class="muted"></span></label>
            <input type="password" id="cfg-groq_api_key" placeholder="gsk_...[[unchanged]]" autocomplete="off" />
          </div>
          <div class="field">
            <label>Groq [[model]]</label>
            <input type="text" id="cfg-groq_model" list="groq-model-list" />
            <datalist id="groq-model-list">
              <option value="llama-3.3-70b-versatile"></option>
              <option value="qwen/qwen3-32b"></option>
              <option value="llama-3.1-8b-instant"></option>
            </datalist>
          </div>
          <button type="button" class="btn btn-primary" id="btn-save-models">💾 [[saveModels]]</button>
          <div id="ai-test-result" class="muted" style="margin-top:12px;"></div>
        </div>

        <div class="panel">
          <div class="panel-head">
            <h2>🔑 [[change]]</h2>
          </div>
          <p class="muted">[[hash]] <code>system_settings</code>[[override]] <code>.env</code> [[initial]]</p>
          <form id="admin-pwd-form">
            <div class="field">
              <label>[[currentPassword]]</label>
              <input type="password" id="pwd-current" required />
            </div>
            <div class="field">
              <label>[[newPassword]]</label>
              <input type="password" id="pwd-new" required minlength="10" />
            </div>
            <button type="submit" class="btn btn-primary">[[updatePassword]]</button>
          </form>
        </div>
      </div>
    </section>
  </div>

  <div class="toast" id="toast"></div>

  <script>
    let cachedOverview = null;
    function esc(s){return String(s??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}
    function showToast(msg, isErr=false){
      const t = document.getElementById('toast');
      t.textContent = msg;
      t.className = isErr ? 'toast err' : 'toast';
      t.style.display = 'block';
      clearTimeout(window.__toastTimer);
      window.__toastTimer = setTimeout(()=>{ t.style.display = 'none'; }, 3200);
    }
    async function api(url, opts={}){
      const res = await fetch(url, { headers:{'Content-Type':'application/json'}, ...opts });
      if(res.status === 401){ location.href = '/admin/login'; throw new Error('[[notLoggedIn]]'); }
      const data = await res.json().catch(()=>({}));
      if(!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
      return data;
    }

    function renderUsers(users){
      const q = document.getElementById('user-search').value.trim().toLowerCase();
      const filtered = users.filter(u => {
        if(!q) return true;
        const hay = [u.username, u.display_name, ...u.identities.map(i=>`${i.platform} ${i.platform_user_id}`)].join(' ').toLowerCase();
        return hay.includes(q);
      });
      const tbody = document.getElementById('users-tbody');
      if(!filtered.length){
        tbody.innerHTML = '<tr><td colspan="6" class="muted">[[noResults]]</td></tr>';
        return;
      }
      tbody.innerHTML = filtered.map(u => {
        const idHtml = u.identities.length
          ? u.identities.map(i => `<span class="badge ${esc(i.platform)}">${esc(i.platform.toUpperCase())}: ${esc(i.platform_user_id)} <button title="[[unlink]]" onclick="unlinkId('${esc(u.id)}', ${i.id})">×</button></span>`).join('')
          : '<span class="muted">[[unbound]]</span>';
        const grpHtml = u.groups.length
          ? u.groups.map(g => `<span class="badge">${esc(g.name)} (${esc(g.role)})</span>`).join('')
          : '<span class="muted">[[none]]</span>';
        const activeStr = u.active_group_name ? `<strong>${esc(u.active_group_name)}</strong><br/><code>${esc(u.active_group_id)}</code>` : '<span class="muted">[[unset]]</span>';
        return `<tr>
          <td><strong>${esc(u.display_name)}</strong><div class="muted">@${esc(u.username)}</div></td>
          <td>${idHtml}</td>
          <td>${activeStr}</td>
          <td>${grpHtml}</td>
          <td class="muted">${esc(u.created_at.slice(0,16).replace('T',' '))}</td>
          <td><button class="btn btn-sm btn-danger" onclick="deleteUser('${esc(u.id)}','${esc(u.username)}')">[[delete]]</button></td>
        </tr>`;
      }).join('');
    }

    function renderGroups(groups, users){
      const ownerSel = document.getElementById('new-group-owner');
      ownerSel.innerHTML = users.length
        ? users.map(u => `<option value="${esc(u.id)}">[[creator]]${esc(u.display_name)} (@${esc(u.username)})</option>`).join('')
        : '<option value="">[[noUsers]]</option>';

      const tbody = document.getElementById('groups-tbody');
      if(!groups.length){
        tbody.innerHTML = '<tr><td colspan="5" class="muted">[[noGroups]]</td></tr>';
        return;
      }
      tbody.innerHTML = groups.map(g => {
        const memHtml = g.members.length
          ? g.members.map(m => `<span class="badge">${esc(m.display_name)} (@${esc(m.username)}) · ${esc(m.role)} <button title="[[remove]]" onclick="removeMember('${esc(g.id)}','${esc(m.user_id)}')">×</button></span>`).join('')
          : '<span class="muted">[[empty]]</span>';
        return `<tr>
          <td><strong>${esc(g.name)}</strong><div><code>${esc(g.id)}</code></div></td>
          <td>
            <select onchange="changeGroupMode('${esc(g.id)}', this.value)" style="max-width:150px;">
              ${__MODES__.map(mode => `<option value="${mode}" ${g.default_mode===mode?'selected':''}>${mode}</option>`).join('')}
            </select>
          </td>
          <td>${memHtml}</td>
          <td><div class="muted" style="margin-top:4px;">[[total]] ${g.total_turns} [[turn]]</div></td>
          <td><button class="btn btn-sm btn-danger" data-name="${esc(g.name)}" onclick="deleteGroup('${esc(g.id)}', this.dataset.name)">[[deleteGroup]]</button></td>
        </tr>`;
      }).join('');
    }

    async function loadOverview(){
      const data = await api('/admin/api/overview');
      cachedOverview = data;
      const s = data.stats;
      const pc = s.platform_counts || {};
      document.getElementById('kpi-grid').innerHTML = `
        <div class="kpi"><div class="kpi-label">[[userCount]]</div><div class="kpi-val">${s.total_users}</div><div class="kpi-sub">[[unified]]</div></div>
        <div class="kpi"><div class="kpi-label">[[linkedCount]]</div><div class="kpi-val">${s.total_identities}</div><div class="kpi-sub">LINE ${pc.line||0} · Slack ${pc.slack||0} · Telegram ${pc.telegram||0} · Messenger ${pc.messenger||0}</div></div>
        <div class="kpi"><div class="kpi-label">[[groupCount]]</div><div class="kpi-val">${s.total_groups}</div><div class="kpi-sub">[[custom]]</div></div>
        <div class="kpi"><div class="kpi-label">[[messages]]</div><div class="kpi-val">${s.total_turns}</div><div class="kpi-sub">[[recent]] ${s.memory_window_size} [[turn]]</div></div>
        <div class="kpi"><div class="kpi-label">[[engine]]</div><div class="kpi-val" style="font-size:20px;text-transform:uppercase;">${esc(s.ai_provider)}</div><div class="kpi-sub">[[live]]</div></div>
      `;
      renderUsers(data.users);
      renderGroups(data.groups, data.users);
    }

    function updateWebhookUrls(base){
      const clean = (base || location.origin).replace(/\\/+$/,'');
      document.getElementById('url-telegram-webhook').textContent = `${clean}/webhooks/telegram`;
      document.getElementById('url-messenger-webhook').textContent = `${clean}/webhooks/messenger`;
      document.getElementById('url-line-webhook').textContent = `${clean}/webhooks/line`;
      document.getElementById('url-line-oauth').textContent = `${clean}/auth/oauth/line/callback`;
      document.getElementById('url-slack-events').textContent = `${clean}/webhooks/slack/events`;
      document.getElementById('url-slack-cmd').textContent = `${clean}/webhooks/slack/commands`;
      document.getElementById('url-slack-oauth').textContent = `${clean}/auth/oauth/slack/callback`;
    }

    function setSecretMask(key, obj){
      const el = document.getElementById(`mask-${key}`);
      if(!el) return;
      el.innerHTML = obj?.configured
        ? `<span class="badge ok">[[set]] ${esc(obj.masked)}</span>`
        : '<span class="badge warn">[[notSet]]</span>';
    }

    const channelFields = document.querySelectorAll('#tab-channels input[id^="cfg-"]:not(#cfg-app-base-url)');
    async function loadSettings(){
      const cfg = await api('/admin/api/settings');
      document.getElementById('cfg-app-base-url').value = cfg.app_base_url || '';
      document.getElementById('cfg-enable-simulator').value = String(Boolean(cfg.enable_simulator));
      channelFields.forEach(input => {
        const key = input.id.slice(4);
        if(input.type === 'password') setSecretMask(key, cfg[key]);
        input.value = input.type === 'password' ? '' : cfg[key] || '';
      });
      document.getElementById('cfg-ai_provider').value = cfg.ai_provider || 'demo';
      document.getElementById('cfg-memory_window_size').value = cfg.memory_window_size || 8;
      document.getElementById('cfg-gemini_model').value = cfg.gemini_model || 'gemini-3.5-flash-lite';
      document.getElementById('cfg-groq_model').value = cfg.groq_model || 'llama-3.3-70b-versatile';

      ['gemini_api_key','groq_api_key'].forEach(k => {
        setSecretMask(k, cfg[k]);
        const inp = document.getElementById(`cfg-${k}`);
        if(inp) inp.value = '';
      });

      const lineReady = cfg.line_channel_secret?.configured && cfg.line_channel_access_token?.configured;
      document.getElementById('line-status-badge').textContent = lineReady ? '● Bot [[ready]]' : '○ [[missingKeys]]';
      const slackReady = cfg.slack_signing_secret?.configured && cfg.slack_bot_token?.configured;
      document.getElementById('slack-status-badge').textContent = slackReady ? '● App [[ready]]' : '○ [[missingKeys]]';
      const telegramReady = cfg.telegram_bot_token?.configured && cfg.telegram_webhook_secret?.configured;
      document.getElementById('telegram-status-badge').textContent = telegramReady ? '● [[set]]' : '○ [[missingKeys]]';
      const messengerReady = cfg.messenger_page_id && cfg.messenger_page_access_token?.configured
        && cfg.messenger_app_secret?.configured && cfg.messenger_verify_token?.configured;
      document.getElementById('messenger-status-badge').textContent = messengerReady ? '● [[set]]' : '○ [[missingKeys]]';
      updateWebhookUrls(cfg.app_base_url);
    }

    async function unlinkId(userId, identityId){
      if(!confirm('[[askUnlink]]')) return;
      try {
        await api(`/admin/api/users/${userId}/identities/${identityId}`, { method:'DELETE' });
        showToast('[[unlinkedOk]]');
        await loadOverview();
      } catch(e){ showToast(e.message, true); }
    }
    async function deleteUser(userId, username){
      if(!confirm(`[[askDelete]] @${username} [[deleteLinks]]`)) return;
      try {
        await api(`/admin/api/users/${userId}`, { method:'DELETE' });
        showToast(`[[deleted]] @${username}`);
        await loadOverview();
      } catch(e){ showToast(e.message, true); }
    }
    async function changeGroupMode(groupId, mode){
      try {
        await api(`/admin/api/groups/${groupId}`, { method:'PATCH', body:JSON.stringify({ default_mode: mode }) });
        showToast(`[[modeChanged]] ${mode}`);
      } catch(e){ showToast(e.message, true); }
    }
    async function removeMember(groupId, userId){
      if(!confirm('[[askRemove]]')) return;
      try {
        await api(`/admin/api/groups/${groupId}/members/${userId}`, { method:'DELETE' });
        showToast('[[removedMember]]');
        await loadOverview();
      } catch(e){ showToast(e.message, true); }
    }
    async function deleteGroup(groupId, name){
      if(!confirm(`[[askDeleteGroup]] “${name}[[deleteHistory]]`)) return;
      try {
        await api(`/admin/api/groups/${groupId}`, { method:'DELETE' });
        showToast(`[[groupDeleted]] “${name}”`);
        await loadOverview();
      } catch(e){ showToast(e.message, true); }
    }

    document.querySelectorAll('.tab').forEach(btn => {
      btn.onclick = () => {
        document.querySelectorAll('.tab').forEach(b => b.classList.remove('active'));
        document.querySelectorAll('.section').forEach(s => s.classList.remove('active'));
        btn.classList.add('active');
        document.getElementById(`tab-${btn.dataset.tab}`).classList.add('active');
      };
    });

    document.getElementById('user-search').addEventListener('input', () => {
      if(cachedOverview) renderUsers(cachedOverview.users);
    });
    document.getElementById('btn-refresh').onclick = async () => {
      await Promise.all([loadOverview(), loadSettings()]);
      showToast('[[updated]]');
    };
    document.getElementById('cfg-app-base-url').addEventListener('input', e => updateWebhookUrls(e.target.value));

    document.querySelectorAll('[data-copy-target]').forEach(btn => {
      btn.onclick = async () => {
        const txt = document.getElementById(btn.dataset.copyTarget).textContent;
        await navigator.clipboard.writeText(txt);
        showToast(`[[copiedValue]]${txt}`);
      };
    });

    document.getElementById('admin-create-group-form').onsubmit = async e => {
      e.preventDefault();
      const ownerId = document.getElementById('new-group-owner').value;
      if(!ownerId){ showToast('[[needUser]]', true); return; }
      try {
        await api('/admin/api/groups', {
          method:'POST',
          body:JSON.stringify({
            name: document.getElementById('new-group-name').value.trim(),
            default_mode: document.getElementById('new-group-mode').value,
            owner_user_id: ownerId
          })
        });
        document.getElementById('new-group-name').value = '';
        showToast('[[createdOk]]');
        await loadOverview();
      } catch(err){ showToast(err.message, true); }
    };

    document.getElementById('btn-register-telegram').onclick = async function(){
      const url = document.getElementById('url-telegram-webhook').textContent;
      if(!confirm('[[confirmTelegram]]\\n' + url)) return;
      this.disabled = true;
      try {
        await api('/admin/api/settings/telegram/webhook', {method:'POST', body:JSON.stringify({url})});
        showToast('[[telegramRegistered]]');
      } catch(err){ showToast(err.message, true); }
      finally { this.disabled = false; }
    };

    document.getElementById('btn-save-channels').onclick = async () => {
      try {
        await api('/admin/api/settings', {
          method:'PUT',
          body:JSON.stringify({
            updates: {
              app_base_url: document.getElementById('cfg-app-base-url').value.trim(),
              ...Object.fromEntries(Array.from(channelFields, input => [input.id.slice(4), input.value.trim()])),
            }
          })
        });
        showToast('[[saved]]');
        await loadSettings();
      } catch(err){ showToast(err.message, true); }
    };

    document.getElementById('btn-save-models').onclick = async () => {
      try {
        await api('/admin/api/settings', {
          method:'PUT',
          body:JSON.stringify({
            updates: {
              ai_provider: document.getElementById('cfg-ai_provider').value,
              memory_window_size: Number(document.getElementById('cfg-memory_window_size').value),
              gemini_api_key: document.getElementById('cfg-gemini_api_key').value,
              gemini_model: document.getElementById('cfg-gemini_model').value.trim(),
              groq_api_key: document.getElementById('cfg-groq_api_key').value,
              groq_model: document.getElementById('cfg-groq_model').value.trim(),
            }
          })
        });
        showToast('AI [[modelsSaved]]');
        await Promise.all([loadSettings(), loadOverview()]);
      } catch(err){ showToast(err.message, true); }
    };

    document.getElementById('btn-test-ai').onclick = async () => {
      const box = document.getElementById('ai-test-result');
      box.textContent = '⏳ [[testing]]';
      try {
        const res = await api('/admin/api/settings/test-ai', { method:'POST' });
        box.innerHTML = `<span class="badge ok">✓ ${esc(res.model_label)} (${res.latency_ms}ms)</span><div style="margin-top:6px;color:#e2e8f0;">📌 [[literal]]${esc(res.truth)}</div>`;
      } catch(err){
        box.innerHTML = `<span style="color:var(--err);">❌ ${esc(err.message)}</span>`;
      }
    };

    document.getElementById('admin-pwd-form').onsubmit = async e => {
      e.preventDefault();
      try {
        await api('/admin/api/password', {
          method:'POST',
          body:JSON.stringify({
            current_password: document.getElementById('pwd-current').value,
            new_password: document.getElementById('pwd-new').value,
          })
        });
        document.getElementById('pwd-current').value = '';
        document.getElementById('pwd-new').value = '';
        showToast('[[passwordUpdated]]');
      } catch(err){ showToast(err.message, true); }
    };

    Promise.all([loadOverview(), loadSettings()]).catch(err => showToast(err.message, true));
  </script>
</body>
</html>"""

from __future__ import annotations

import html
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import Settings
from ..core.engine import HybridEngine
from ..core.security import sign_session_cookie, verify_session_cookie
from ..models import Group, GroupMember, MessageTurn, PlatformIdentity, User
from ..services import config_service, group_service

ADMIN_COOKIE = "subtext_admin_session"
ADMIN_SUBJECT = "__local_admin__"


class AdminSettingsPayload(BaseModel):
    updates: dict[str, Any]
    clear_secrets: list[str] = []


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
<html lang="zh-Hant">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>管理後台登入 · 講人話 talk-human</title>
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
  <div class="card">
    <h1>🛠️ 本機管理後台</h1>
    <p>監控所有登入人員與群組，並集中管理 LINE Bot、Slack App 與 AI 模型設定。</p>
    {err_html}
    <form method="post" action="/admin/login">
      <label for="password">管理員密碼（初始值見 <code>.env</code> 的 <code>ADMIN_PASSWORD</code>，預設 <code>admin123</code>）</label>
      <input id="password" name="password" type="password" required autofocus placeholder="輸入管理員密碼" />
      <button type="submit">進入管理後台</button>
    </form>
    <div class="links">
      <a href="/portal">← 返回使用者前台</a>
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
                url=f"/admin/login?{urlencode({'err': '管理員密碼錯誤'})}", status_code=303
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
        return HTMLResponse(_ADMIN_DASHBOARD_HTML)

    # ---------- Admin JSON APIs ----------
    @router.get("/api/overview", dependencies=[Depends(require_admin)])
    def api_overview(db: Session = Depends(get_db)) -> dict[str, Any]:
        users = list(db.scalars(select(User).order_by(User.created_at.desc())).all())
        identities = list(db.scalars(select(PlatformIdentity)).all())
        groups = list(db.scalars(select(Group).order_by(Group.created_at.desc())).all())
        members = list(db.scalars(select(GroupMember)).all())

        total_turns = int(db.scalar(select(func.count(MessageTurn.id))) or 0)

        # Count turns per group & targets per group
        turn_stats_rows = db.execute(
            select(
                MessageTurn.group_id,
                MessageTurn.target_name,
                func.count(MessageTurn.id),
            ).group_by(MessageTurn.group_id, MessageTurn.target_name)
        ).all()
        group_targets: dict[str, list[dict[str, Any]]] = {}
        group_turn_counts: dict[str, int] = {}
        for gid, tname, cnt in turn_stats_rows:
            group_targets.setdefault(gid, []).append({"name": tname, "turns": int(cnt)})
            group_turn_counts[gid] = group_turn_counts.get(gid, 0) + int(cnt)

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
                "targets": group_targets.get(g.id, []),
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
            raise HTTPException(status_code=404, detail="找不到該平台綁定紀錄")
        db.delete(ident)
        db.commit()
        return {"ok": True}

    @router.delete("/api/users/{user_id}", dependencies=[Depends(require_admin)])
    def api_delete_user(user_id: str, db: Session = Depends(get_db)) -> dict[str, bool]:
        user = db.get(User, user_id)
        if not user:
            raise HTTPException(status_code=404, detail="找不到該使用者")
        db.delete(user)
        db.commit()
        return {"ok": True}

    @router.post("/api/groups", dependencies=[Depends(require_admin)])
    def api_create_group(payload: AdminCreateGroupPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
        owner = db.get(User, payload.owner_user_id)
        if not owner:
            raise HTTPException(status_code=404, detail="找不到指定的建立者帳號")
        try:
            group = group_service.create_group(
                db, owner, name=payload.name, default_mode=payload.default_mode  # type: ignore[arg-type]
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
            raise HTTPException(status_code=404, detail="找不到該群組")
        if payload.name is not None and payload.name.strip():
            group.name = payload.name.strip()[:80]
        if payload.default_mode is not None:
            mode = payload.default_mode.strip().lower()
            if mode not in ("auto", "workplace", "dating"):
                raise HTTPException(status_code=400, detail="無效模式，僅支援 auto/workplace/dating")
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
            raise HTTPException(status_code=404, detail="該使用者不在此群組中")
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
            raise HTTPException(status_code=404, detail="找不到該群組")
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

    @router.post("/api/settings/test-ai", dependencies=[Depends(require_admin)])
    async def api_test_ai() -> dict[str, Any]:
        sample = "這案子老闆很看重喔！你再想想這樣交出去合不合適，明天開會前我不想看到任何意外：）"
        try:
            output = await engine.analyze(
                context_prompt=f"## 測試訊息\n{sample}",
                latest_message=sample,
                requested_mode="workplace",
                window_turns_used=0,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"引擎測試失敗：{exc}") from exc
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
            raise HTTPException(status_code=400, detail="目前管理員密碼不正確")
        try:
            config_service.set_admin_password(db, payload.new_password)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True}

    return router


_ADMIN_DASHBOARD_HTML = """<!doctype html>
<html lang="zh-Hant">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>本機管理後台 · 講人話 talk-human</title>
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
    .badge.ok { background:rgba(52,211,153,0.15); color:#6ee7b7; }
    .badge.warn { background:rgba(251,191,36,0.15); color:#fde68a; }
    .badge button {
      background:none; border:none; color:inherit; cursor:pointer; padding:0 0 0 3px; font-weight:700;
    }

    .grid2 { display:grid; grid-template-columns:repeat(auto-fit, minmax(340px, 1fr)); gap:16px; }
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
  <div class="shell">
    <header class="topbar">
      <div class="brand">
        <h1>🛠️ 講人話（talk-human）· 本機管理後台</h1>
        <p>即時監控所有登入人員、群組分群、LINE / Slack Webhook 設定與 AI 推理引擎（持久化於 MariaDB）</p>
      </div>
      <div class="nav-actions">
        <button class="btn" id="btn-refresh">🔄 重新整理</button>
        <a class="btn" href="/portal">🌐 使用者前台</a>
        <a class="btn" href="/simulator">🧪 Bot 模擬器</a>
        <form method="post" action="/admin/logout" style="margin:0;">
          <button type="submit" class="btn btn-danger">登出後台</button>
        </form>
      </div>
    </header>

    <div class="kpi-grid" id="kpi-grid"></div>

    <nav class="tabs">
      <button class="tab active" data-tab="users">👥 登入人員監控</button>
      <button class="tab" data-tab="groups">🏷️ 群組與成員監控</button>
      <button class="tab" data-tab="channels">🔌 LINE &amp; Slack 設定</button>
      <button class="tab" data-tab="models">🧠 AI 模型與安全設定</button>
    </nav>

    <!-- Tab 1: Users -->
    <section class="section active" id="tab-users">
      <div class="panel">
        <div class="panel-head">
          <h2>所有已註冊與跨平台綁定人員</h2>
          <input type="text" id="user-search" placeholder="搜尋帳號、名稱、LINE/Slack ID…" style="max-width:280px;" />
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>使用者</th>
                <th>已綁定聊天平台（LINE / Slack）</th>
                <th>目前使用群組</th>
                <th>所屬群組清單</th>
                <th>建立時間</th>
                <th>操作</th>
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
          <h2>後台快速開新群組</h2>
        </div>
        <form id="admin-create-group-form" class="inline-form">
          <input type="text" id="new-group-name" required placeholder="群組名稱（例如：公司群）" style="max-width:220px;" />
          <select id="new-group-mode" style="max-width:190px;">
            <option value="workplace">workplace（職場去噪）</option>
            <option value="dating">dating（直男救星）</option>
            <option value="auto">auto（自動路由）</option>
          </select>
          <select id="new-group-owner" style="max-width:220px;"></select>
          <button type="submit" class="btn btn-primary">＋ 建立群組</button>
        </form>
      </div>

      <div class="panel">
        <div class="panel-head">
          <h2>所有群組與成員總覽</h2>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>群組名稱 / ID</th>
                <th>預設 Skill 模式</th>
                <th>群組成員（可移除）</th>
                <th>對象脈絡 &amp; 輪數</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody id="groups-tbody"></tbody>
          </table>
        </div>
      </div>
    </section>

    <!-- Tab 3: LINE & Slack Settings -->
    <section class="section" id="tab-channels">
      <div class="panel">
        <div class="panel-head">
          <h2>🌐 伺服器對外網址與模擬器開關</h2>
        </div>
        <div class="grid2">
          <div class="field">
            <label>APP_BASE_URL（LINE / Slack Webhook 與登入連結使用的網址）</label>
            <input type="text" id="cfg-app-base-url" placeholder="http://127.0.0.1:8000 或 https://your-domain.ngrok-free.app" />
          </div>
          <div class="field">
            <label>本機測試模擬器（/simulator）</label>
            <select id="cfg-enable-simulator">
              <option value="true">啟用（本機開發測試推薦）</option>
              <option value="false">停用（正式上線建議關閉）</option>
            </select>
          </div>
        </div>
      </div>

      <div class="grid2">
        <div class="panel">
          <div class="panel-head">
            <h2>💬 LINE Bot &amp; LINE Login 設定</h2>
            <span class="badge line" id="line-status-badge">檢查中</span>
          </div>
          <div class="url-box"><span>Webhook: <code id="url-line-webhook"></code></span><button type="button" class="btn btn-sm" data-copy-target="url-line-webhook">複製</button></div>
          <div class="url-box"><span>OAuth Callback: <code id="url-line-oauth"></code></span><button type="button" class="btn btn-sm" data-copy-target="url-line-oauth">複製</button></div>

          <div class="field">
            <label><span>LINE Channel Secret（Messaging API）</span><span id="mask-line_channel_secret" class="muted"></span></label>
            <input type="password" id="cfg-line_channel_secret" placeholder="留空表示保留目前設定" autocomplete="off" />
          </div>
          <div class="field">
            <label><span>LINE Channel Access Token</span><span id="mask-line_channel_access_token" class="muted"></span></label>
            <input type="password" id="cfg-line_channel_access_token" placeholder="留空表示保留目前設定" autocomplete="off" />
          </div>
          <div class="field">
            <label><span>LINE Login Channel ID（選填，OAuth 用）</span></label>
            <input type="text" id="cfg-line_login_channel_id" placeholder="例如 2001234567" />
          </div>
          <div class="field">
            <label><span>LINE Login Channel Secret</span><span id="mask-line_login_channel_secret" class="muted"></span></label>
            <input type="password" id="cfg-line_login_channel_secret" placeholder="留空表示保留目前設定" autocomplete="off" />
          </div>
        </div>

        <div class="panel">
          <div class="panel-head">
            <h2>⚡ Slack App &amp; OAuth 設定</h2>
            <span class="badge slack" id="slack-status-badge">檢查中</span>
          </div>
          <div class="url-box"><span>Events API: <code id="url-slack-events"></code></span><button type="button" class="btn btn-sm" data-copy-target="url-slack-events">複製</button></div>
          <div class="url-box"><span>Slash Commands: <code id="url-slack-cmd"></code></span><button type="button" class="btn btn-sm" data-copy-target="url-slack-cmd">複製</button></div>
          <div class="url-box"><span>OAuth Callback: <code id="url-slack-oauth"></code></span><button type="button" class="btn btn-sm" data-copy-target="url-slack-oauth">複製</button></div>

          <div class="field">
            <label><span>Slack Signing Secret</span><span id="mask-slack_signing_secret" class="muted"></span></label>
            <input type="password" id="cfg-slack_signing_secret" placeholder="留空表示保留目前設定" autocomplete="off" />
          </div>
          <div class="field">
            <label><span>Slack Bot Token (xoxb-...)</span><span id="mask-slack_bot_token" class="muted"></span></label>
            <input type="password" id="cfg-slack_bot_token" placeholder="留空表示保留目前設定" autocomplete="off" />
          </div>
          <div class="field">
            <label><span>Slack Client ID（選填，OAuth 用）</span></label>
            <input type="text" id="cfg-slack_client_id" placeholder="Slack App Client ID" />
          </div>
          <div class="field">
            <label><span>Slack Client Secret</span><span id="mask-slack_client_secret" class="muted"></span></label>
            <input type="password" id="cfg-slack_client_secret" placeholder="留空表示保留目前設定" autocomplete="off" />
          </div>
        </div>
      </div>

      <div style="display:flex; justify-content:flex-end;">
        <button type="button" class="btn btn-primary" id="btn-save-channels">💾 儲存 LINE / Slack 與基本設定（立即生效）</button>
      </div>
    </section>

    <!-- Tab 4: Model & Security Settings -->
    <section class="section" id="tab-models">
      <div class="grid2">
        <div class="panel">
          <div class="panel-head">
            <h2>🧠 推理引擎與滑動記憶視窗</h2>
            <button type="button" class="btn btn-sm" id="btn-test-ai">🧪 測試目前引擎</button>
          </div>
          <div class="field">
            <label>目前啟用引擎 (AI_PROVIDER)</label>
            <select id="cfg-ai_provider">
              <option value="demo">demo（離線模擬模式，免 API Key）</option>
              <option value="gemini">gemini（Google Gemini Flash 雲端 API）</option>
              <option value="groq">groq（Groq 高速雲端 API）</option>
            </select>
          </div>
          <div class="field">
            <label>滑動視窗輪數（5 ~ 10 輪）</label>
            <input type="number" id="cfg-memory_window_size" min="5" max="10" value="8" />
          </div>
          <hr style="border:none;border-top:1px solid var(--border);margin:14px 0;" />
          <div class="field">
            <label><span>Gemini API Key</span><span id="mask-gemini_api_key" class="muted"></span></label>
            <input type="password" id="cfg-gemini_api_key" placeholder="AIza...（留空保留原值）" autocomplete="off" />
          </div>
          <div class="field">
            <label>Gemini 模型名稱</label>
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
            <input type="password" id="cfg-groq_api_key" placeholder="gsk_...（留空保留原值）" autocomplete="off" />
          </div>
          <div class="field">
            <label>Groq 模型名稱</label>
            <input type="text" id="cfg-groq_model" list="groq-model-list" />
            <datalist id="groq-model-list">
              <option value="llama-3.3-70b-versatile"></option>
              <option value="qwen/qwen3-32b"></option>
              <option value="llama-3.1-8b-instant"></option>
            </datalist>
          </div>
          <button type="button" class="btn btn-primary" id="btn-save-models">💾 儲存模型設定（立即生效）</button>
          <div id="ai-test-result" class="muted" style="margin-top:12px;"></div>
        </div>

        <div class="panel">
          <div class="panel-head">
            <h2>🔑 修改後台管理員密碼</h2>
          </div>
          <p class="muted">密碼會以 PBKDF2-SHA256 雜湊後寫入 MariaDB <code>system_settings</code>，覆蓋 <code>.env</code> 的初始密碼。</p>
          <form id="admin-pwd-form">
            <div class="field">
              <label>目前密碼</label>
              <input type="password" id="pwd-current" required />
            </div>
            <div class="field">
              <label>新密碼（至少 6 碼）</label>
              <input type="password" id="pwd-new" required minlength="6" />
            </div>
            <button type="submit" class="btn btn-primary">更新管理員密碼</button>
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
      if(res.status === 401){ location.href = '/admin/login'; throw new Error('未登入'); }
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
        tbody.innerHTML = '<tr><td colspan="6" class="muted">尚無符合條件的登入人員</td></tr>';
        return;
      }
      tbody.innerHTML = filtered.map(u => {
        const idHtml = u.identities.length
          ? u.identities.map(i => `<span class="badge ${esc(i.platform)}">${esc(i.platform.toUpperCase())}: ${esc(i.platform_user_id)} <button title="解除綁定" onclick="unlinkId('${esc(u.id)}', ${i.id})">×</button></span>`).join('')
          : '<span class="muted">尚未綁定平台</span>';
        const grpHtml = u.groups.length
          ? u.groups.map(g => `<span class="badge">${esc(g.name)} (${esc(g.role)})</span>`).join('')
          : '<span class="muted">無</span>';
        const activeStr = u.active_group_name ? `<strong>${esc(u.active_group_name)}</strong><br/><code>${esc(u.active_group_id)}</code>` : '<span class="muted">未選擇</span>';
        return `<tr>
          <td><strong>${esc(u.display_name)}</strong><div class="muted">@${esc(u.username)}</div></td>
          <td>${idHtml}</td>
          <td>${activeStr}</td>
          <td>${grpHtml}</td>
          <td class="muted">${esc(u.created_at.slice(0,16).replace('T',' '))}</td>
          <td><button class="btn btn-sm btn-danger" onclick="deleteUser('${esc(u.id)}','${esc(u.username)}')">刪除</button></td>
        </tr>`;
      }).join('');
    }

    function renderGroups(groups, users){
      const ownerSel = document.getElementById('new-group-owner');
      ownerSel.innerHTML = users.length
        ? users.map(u => `<option value="${esc(u.id)}">建立者：${esc(u.display_name)} (@${esc(u.username)})</option>`).join('')
        : '<option value="">尚無使用者（請先於前台註冊）</option>';

      const tbody = document.getElementById('groups-tbody');
      if(!groups.length){
        tbody.innerHTML = '<tr><td colspan="5" class="muted">尚未建立任何群組</td></tr>';
        return;
      }
      tbody.innerHTML = groups.map(g => {
        const memHtml = g.members.length
          ? g.members.map(m => `<span class="badge">${esc(m.display_name)} (@${esc(m.username)}) · ${esc(m.role)} <button title="移出群組" onclick="removeMember('${esc(g.id)}','${esc(m.user_id)}')">×</button></span>`).join('')
          : '<span class="muted">無成員</span>';
        const targetHtml = g.targets.length
          ? g.targets.map(t => `<span class="badge">${esc(t.name)} (${t.turns}輪)</span>`).join('')
          : '<span class="muted">尚無對話紀錄</span>';
        return `<tr>
          <td><strong>${esc(g.name)}</strong><div><code>${esc(g.id)}</code></div></td>
          <td>
            <select onchange="changeGroupMode('${esc(g.id)}', this.value)" style="max-width:150px;">
              <option value="auto" ${g.default_mode==='auto'?'selected':''}>auto</option>
              <option value="workplace" ${g.default_mode==='workplace'?'selected':''}>workplace</option>
              <option value="dating" ${g.default_mode==='dating'?'selected':''}>dating</option>
            </select>
          </td>
          <td>${memHtml}</td>
          <td>${targetHtml}<div class="muted" style="margin-top:4px;">累計 ${g.total_turns} 輪</div></td>
          <td><button class="btn btn-sm btn-danger" onclick="deleteGroup('${esc(g.id)}','${esc(g.name)}')">刪除群組</button></td>
        </tr>`;
      }).join('');
    }

    async function loadOverview(){
      const data = await api('/admin/api/overview');
      cachedOverview = data;
      const s = data.stats;
      const pc = s.platform_counts || {};
      document.getElementById('kpi-grid').innerHTML = `
        <div class="kpi"><div class="kpi-label">總登入帳號數</div><div class="kpi-val">${s.total_users}</div><div class="kpi-sub">跨平台統一帳號</div></div>
        <div class="kpi"><div class="kpi-label">平台身份綁定</div><div class="kpi-val">${s.total_identities}</div><div class="kpi-sub">LINE ${pc.line||0} · Slack ${pc.slack||0}</div></div>
        <div class="kpi"><div class="kpi-label">群組總數</div><div class="kpi-val">${s.total_groups}</div><div class="kpi-sub">公司群／自訂團體</div></div>
        <div class="kpi"><div class="kpi-label">累計對話輪數</div><div class="kpi-val">${s.total_turns}</div><div class="kpi-sub">滑動視窗 ${s.memory_window_size} 輪</div></div>
        <div class="kpi"><div class="kpi-label">目前 AI 引擎</div><div class="kpi-val" style="font-size:20px;text-transform:uppercase;">${esc(s.ai_provider)}</div><div class="kpi-sub">即時熱切換</div></div>
      `;
      renderUsers(data.users);
      renderGroups(data.groups, data.users);
    }

    function updateWebhookUrls(base){
      const clean = (base || location.origin).replace(/\\/+$/,'');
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
        ? `<span class="badge ok">已設定 ${esc(obj.masked)}</span>`
        : '<span class="badge warn">未設定</span>';
    }

    async function loadSettings(){
      const cfg = await api('/admin/api/settings');
      document.getElementById('cfg-app-base-url').value = cfg.app_base_url || '';
      document.getElementById('cfg-enable-simulator').value = String(Boolean(cfg.enable_simulator));
      document.getElementById('cfg-line_login_channel_id').value = cfg.line_login_channel_id || '';
      document.getElementById('cfg-slack_client_id').value = cfg.slack_client_id || '';
      document.getElementById('cfg-ai_provider').value = cfg.ai_provider || 'demo';
      document.getElementById('cfg-memory_window_size').value = cfg.memory_window_size || 8;
      document.getElementById('cfg-gemini_model').value = cfg.gemini_model || 'gemini-3.5-flash-lite';
      document.getElementById('cfg-groq_model').value = cfg.groq_model || 'llama-3.3-70b-versatile';

      ['line_channel_secret','line_channel_access_token','line_login_channel_secret',
       'slack_signing_secret','slack_bot_token','slack_client_secret',
       'gemini_api_key','groq_api_key'].forEach(k => {
        setSecretMask(k, cfg[k]);
        const inp = document.getElementById(`cfg-${k}`);
        if(inp) inp.value = '';
      });

      const lineReady = cfg.line_channel_secret?.configured && cfg.line_channel_access_token?.configured;
      document.getElementById('line-status-badge').textContent = lineReady ? '● Bot 已就緒' : '○ 待填入憑證';
      const slackReady = cfg.slack_signing_secret?.configured && cfg.slack_bot_token?.configured;
      document.getElementById('slack-status-badge').textContent = slackReady ? '● App 已就緒' : '○ 待填入憑證';
      updateWebhookUrls(cfg.app_base_url);
    }

    async function unlinkId(userId, identityId){
      if(!confirm('確定要解除該平台的登入綁定？')) return;
      try {
        await api(`/admin/api/users/${userId}/identities/${identityId}`, { method:'DELETE' });
        showToast('已解除該平台綁定');
        await loadOverview();
      } catch(e){ showToast(e.message, true); }
    }
    async function deleteUser(userId, username){
      if(!confirm(`確定刪除帳號 @${username} 及其綁定資料？`)) return;
      try {
        await api(`/admin/api/users/${userId}`, { method:'DELETE' });
        showToast(`已刪除 @${username}`);
        await loadOverview();
      } catch(e){ showToast(e.message, true); }
    }
    async function changeGroupMode(groupId, mode){
      try {
        await api(`/admin/api/groups/${groupId}`, { method:'PATCH', body:JSON.stringify({ default_mode: mode }) });
        showToast(`已將群組模式更新為 ${mode}`);
      } catch(e){ showToast(e.message, true); }
    }
    async function removeMember(groupId, userId){
      if(!confirm('確定將此成員移出群組？')) return;
      try {
        await api(`/admin/api/groups/${groupId}/members/${userId}`, { method:'DELETE' });
        showToast('已移出成員');
        await loadOverview();
      } catch(e){ showToast(e.message, true); }
    }
    async function deleteGroup(groupId, name){
      if(!confirm(`確定刪除群組「${name}」及其所有對話紀錄？`)) return;
      try {
        await api(`/admin/api/groups/${groupId}`, { method:'DELETE' });
        showToast(`已刪除群組「${name}」`);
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
      showToast('資料已同步更新');
    };
    document.getElementById('cfg-app-base-url').addEventListener('input', e => updateWebhookUrls(e.target.value));

    document.querySelectorAll('[data-copy-target]').forEach(btn => {
      btn.onclick = async () => {
        const txt = document.getElementById(btn.dataset.copyTarget).textContent;
        await navigator.clipboard.writeText(txt);
        showToast(`已複製：${txt}`);
      };
    });

    document.getElementById('admin-create-group-form').onsubmit = async e => {
      e.preventDefault();
      const ownerId = document.getElementById('new-group-owner').value;
      if(!ownerId){ showToast('請先至少有一個註冊使用者', true); return; }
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
        showToast('群組建立成功！');
        await loadOverview();
      } catch(err){ showToast(err.message, true); }
    };

    document.getElementById('btn-save-channels').onclick = async () => {
      try {
        await api('/admin/api/settings', {
          method:'PUT',
          body:JSON.stringify({
            updates: {
              app_base_url: document.getElementById('cfg-app-base-url').value.trim(),
              enable_simulator: document.getElementById('cfg-enable-simulator').value === 'true',
              line_channel_secret: document.getElementById('cfg-line_channel_secret').value,
              line_channel_access_token: document.getElementById('cfg-line_channel_access_token').value,
              line_login_channel_id: document.getElementById('cfg-line_login_channel_id').value.trim(),
              line_login_channel_secret: document.getElementById('cfg-line_login_channel_secret').value,
              slack_signing_secret: document.getElementById('cfg-slack_signing_secret').value,
              slack_bot_token: document.getElementById('cfg-slack_bot_token').value,
              slack_client_id: document.getElementById('cfg-slack_client_id').value.trim(),
              slack_client_secret: document.getElementById('cfg-slack_client_secret').value,
            }
          })
        });
        showToast('LINE / Slack 設定已寫入 MariaDB 並即時生效！');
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
        showToast('AI 模型與視窗設定已儲存並立即生效！');
        await Promise.all([loadSettings(), loadOverview()]);
      } catch(err){ showToast(err.message, true); }
    };

    document.getElementById('btn-test-ai').onclick = async () => {
      const box = document.getElementById('ai-test-result');
      box.textContent = '⏳ 正在測試推論引擎…';
      try {
        const res = await api('/admin/api/settings/test-ai', { method:'POST' });
        box.innerHTML = `<span class="badge ok">✓ ${esc(res.model_label)} (${res.latency_ms}ms)</span><div style="margin-top:6px;color:#e2e8f0;">📌 一句話真相：${esc(res.truth)}</div>`;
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
        showToast('管理員密碼已更新！');
      } catch(err){ showToast(err.message, true); }
    };

    Promise.all([loadOverview(), loadSettings()]).catch(err => showToast(err.message, true));
  </script>
</body>
</html>"""

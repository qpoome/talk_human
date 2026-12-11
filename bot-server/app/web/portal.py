from __future__ import annotations

import html
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings
from ..core.security import (
    sign_oauth_state,
    sign_session_cookie,
    verify_session_cookie,
)
from ..models import Group, GroupMember, PlatformIdentity, User
from ..services import auth_service, group_service, memory_service

SESSION_COOKIE = "subtext_bot_session"


def _esc(val: str | None) -> str:
    return html.escape(val or "", quote=True)


def _page_shell(title: str, body_html: str, wide: bool = False) -> HTMLResponse:
    max_w = "1140px" if wide else "760px"
    doc = f"""<!doctype html>
<html lang="zh-Hant">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{_esc(title)} · 講人話 talk-human</title>
  <style>
    :root {{
      --bg: #0b0e14; --card: #151b28; --card2: #1a2234; --input: #0e131d;
      --border: rgba(148,163,184,0.2); --text: #f1f5f9; --muted: #94a3b8;
      --accent: #6366f1; --sky: #38bdf8; --ok: #34d399; --err: #f87171;
      --line: #06c755; --slack: #611f69;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; min-height: 100vh; background: radial-gradient(circle at top left, #172036, var(--bg) 55%);
      color: var(--text); font-family: 'Inter', 'Noto Sans TC', 'Microsoft JhengHei', system-ui, sans-serif;
      display: flex; justify-content: center; padding: 26px 16px 48px;
    }}
    .wrap {{ width: 100%; max-width: {max_w}; display: flex; flex-direction: column; gap: 18px; }}
    .card {{
      background: var(--card); border: 1px solid var(--border); border-radius: 16px;
      padding: 20px; box-shadow: 0 14px 32px rgba(0,0,0,0.35);
    }}
    h1, h2, h3 {{ margin: 0 0 8px; }}
    p {{ margin: 6px 0; color: var(--muted); font-size: 13.5px; line-height: 1.6; }}
    .grid2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(290px, 1fr)); gap: 16px; }}
    .portal-grid {{ display: grid; grid-template-columns: minmax(0, 1.05fr) minmax(0, 1fr); gap: 18px; align-items: start; }}
    @media (max-width: 900px) {{ .portal-grid {{ grid-template-columns: 1fr; }} }}
    label {{ display: block; font-size: 12px; color: var(--muted); margin: 10px 0 4px; }}
    input, select, textarea {{
      width: 100%; padding: 9px 11px; border-radius: 9px; border: 1px solid var(--border);
      background: var(--input); color: var(--text); font-size: 14px;
    }}
    button, .btn {{
      display: inline-block; text-decoration: none; text-align: center; cursor: pointer;
      border: 1px solid transparent; border-radius: 9px; padding: 9px 14px; font-size: 13.5px; font-weight: 600;
      background: var(--accent); color: #fff; margin-top: 10px;
    }}
    .btn-sm {{ padding: 5px 10px; font-size: 12px; border-radius: 7px; margin-top: 0; }}
    .btn-ghost {{ background: rgba(148,163,184,0.12); border-color: var(--border); color: var(--text); }}
    .btn-ghost:hover {{ background: rgba(148,163,184,0.22); }}
    .btn-danger {{ background: rgba(248,113,113,0.14); border-color: rgba(248,113,113,0.35); color: #fecaca; }}
    .btn-line {{ background: var(--line); color: #fff; }}
    .btn-slack {{ background: var(--slack); color: #fff; }}
    .banner {{ padding: 12px 14px; border-radius: 10px; font-size: 13.5px; margin-top: 10px; }}
    .banner.ok {{ background: rgba(52,211,153,0.14); border: 1px solid rgba(52,211,153,0.4); color: #a7f3d0; }}
    .banner.err {{ background: rgba(248,113,113,0.14); border: 1px solid rgba(248,113,113,0.4); color: #fecaca; }}
    .banner.info {{ background: rgba(99,102,241,0.14); border: 1px solid rgba(99,102,241,0.4); color: #c7d2fe; }}
    code {{
      background: rgba(148,163,184,0.16); padding: 2px 6px; border-radius: 6px;
      font-family: ui-monospace, Consolas, monospace; font-size: 12.5px; color: #e2e8f0;
    }}
    .list {{ display: flex; flex-direction: column; gap: 10px; margin-top: 10px; }}
    .row {{
      display: flex; justify-content: space-between; align-items: center; gap: 10px; flex-wrap: wrap;
      padding: 11px 13px; border-radius: 11px; background: var(--input); border: 1px solid var(--border);
      font-size: 13.5px;
    }}
    .row.active-group {{
      border-color: var(--accent); background: rgba(99,102,241,0.12);
    }}
    .badge {{
      display: inline-flex; align-items: center; gap: 4px; padding: 2px 8px; border-radius: 999px;
      font-size: 11.5px; font-weight: 600; background: rgba(148,163,184,0.15); color: #e2e8f0;
    }}
    .badge.ok {{ background: rgba(52,211,153,0.16); color: #6ee7b7; }}
    .badge.line {{ background: rgba(6,199,85,0.18); color: #86efac; }}
    .badge.slack {{ background: rgba(192,132,252,0.18); color: #e9d5ff; }}
    .oauth-row {{ display: flex; gap: 10px; flex-wrap: wrap; margin-top: 8px; }}
    .topbar {{
      display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px;
    }}
    .actions {{ display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }}
    .muted {{ color: var(--muted); font-size: 12.5px; }}
  </style>
</head>
<body>
  <div class="wrap">
    {body_html}
  </div>
</body>
</html>"""
    return HTMLResponse(content=doc)


def _build_oauth_buttons(settings: Settings, bind_code: str | None = None) -> str:
    buttons: list[str] = []
    if settings.line_login_channel_id and settings.line_login_channel_secret:
        qs = urlencode({"bind_code": bind_code}) if bind_code else ""
        href = f"/auth/oauth/line?{qs}" if qs else "/auth/oauth/line"
        buttons.append(f'<a class="btn btn-line" href="{_esc(href)}">使用 LINE Login 登入</a>')
    if settings.slack_client_id and settings.slack_client_secret:
        qs = urlencode({"bind_code": bind_code}) if bind_code else ""
        href = f"/auth/oauth/slack?{qs}" if qs else "/auth/oauth/slack"
        buttons.append(f'<a class="btn btn-slack" href="{_esc(href)}">使用 Slack 登入</a>')

    if not buttons:
        return (
            '<p style="font-size:12px;">💡 提示：管理員在 <code>/admin</code> 填入 LINE Login 或 Slack OAuth 憑證後，此處會自動顯示一鍵社群登入按鈕。</p>'
        )
    return f'<div class="oauth-row">{"".join(buttons)}</div>'


def create_portal_router(settings: Settings, get_db) -> APIRouter:
    router = APIRouter(prefix="/auth", tags=["user-portal"])

    def current_user(request: Request, db: Session) -> User | None:
        uid = verify_session_cookie(request.cookies.get(SESSION_COOKIE), settings.secret_key)
        if not uid:
            return None
        return auth_service.get_user_by_id(db, uid)

    @router.get("", response_class=HTMLResponse)
    def auth_home(
        request: Request,
        msg: str | None = None,
        err: str | None = None,
        bind_code_out: str | None = None,
        inspect: str | None = None,
        db: Session = Depends(get_db),
    ) -> HTMLResponse:
        user = current_user(request, db)
        notice = ""
        if msg:
            notice += f'<div class="banner ok">{_esc(msg)}</div>'
        if err:
            notice += f'<div class="banner err">{_esc(err)}</div>'

        if not user:
            oauth_html = _build_oauth_buttons(settings)
            return _page_shell(
                "使用者前台登入",
                f"""
                <div class="card">
                  <div class="topbar">
                    <div>
                      <h1>🗣️ 講人話（talk-human）· 使用者前台</h1>
                      <p>跨平台統一帳號入口：登入後可綁定 <strong>LINE</strong>、<strong>Slack</strong>，指定群組並查看群組人員。</p>
                    </div>
                    <a class="btn btn-ghost btn-sm" href="/admin">🛠️ 管理後台</a>
                  </div>
                  {notice}
                  {oauth_html}
                </div>
                <div class="grid2">
                  <div class="card">
                    <h2>登入既有帳號</h2>
                    <form method="post" action="/auth/login">
                      <label>帳號 (Username)</label>
                      <input name="username" required placeholder="例如: alex" />
                      <label>密碼</label>
                      <input name="password" type="password" required />
                      <button type="submit">登入前台</button>
                    </form>
                  </div>
                  <div class="card">
                    <h2>註冊新帳號</h2>
                    <form method="post" action="/auth/register">
                      <label>帳號 (3~32 碼英數)</label>
                      <input name="username" required placeholder="例如: alex" />
                      <label>顯示名稱</label>
                      <input name="display_name" required placeholder="例如: Alex" />
                      <label>密碼 (至少 6 碼)</label>
                      <input name="password" type="password" required minlength="6" />
                      <button type="submit">建立帳號並登入</button>
                    </form>
                  </div>
                </div>
                """,
            )

        identities = auth_service.list_user_identities(db, user.id)
        groups = group_service.list_user_groups(db, user)

        # Pick which group to inspect in the right-hand member/target panel
        inspected_group_id = inspect or user.active_group_id or (groups[0].id if groups else None)
        inspected_group = (
            db.get(Group, inspected_group_id)
            if inspected_group_id and any(g.id == inspected_group_id for g in groups)
            else None
        )

        id_rows = "".join(
            f"""
            <div class="row">
              <div>
                <span class="badge {_esc(i.platform)}">{_esc(i.platform.upper())}</span>
                <code>{_esc(i.platform_user_id)}</code>
              </div>
              <form method="post" action="/auth/identities/{i.id}/unlink" style="margin:0;">
                <button type="submit" class="btn btn-danger btn-sm">解除綁定</button>
              </form>
            </div>
            """
            for i in identities
        ) or '<p class="muted">尚未綁定 LINE 或 Slack。請點擊上方「產生綁定碼」，或在聊天室傳送 <code>/login</code>。</p>'

        group_rows = "".join(
            f"""
            <div class="row {'active-group' if g.is_active else ''}">
              <div>
                <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                  <strong>{_esc(g.name)}</strong>
                  <code>{_esc(g.id)}</code>
                  {'<span class="badge ok">★ 目前指定群組</span>' if g.is_active else ''}
                </div>
                <div class="muted" style="margin-top:3px;">模式：{_esc(g.default_mode)} · 成員：{g.member_count} 人 · 你的角色：{_esc(g.role)}</div>
              </div>
              <div class="actions">
                <button type="button" class="btn btn-ghost btn-sm" onclick="loadGroupDetail('{_esc(g.id)}')">👥 查看人員</button>
                {
                    ''
                    if g.is_active
                    else f'<form method="post" action="/auth/groups/{_esc(g.id)}/select" style="margin:0;"><button type="submit" class="btn btn-sm">設為目前群組</button></form>'
                }
              </div>
            </div>
            """
            for g in groups
        ) or '<p class="muted">尚未加入任何群組，請在下方建立（如「公司群」）或輸入群組 ID 加入。</p>'

        code_banner = (
            f'<div class="banner info">請於 10 分鐘內在 LINE 或 Slack 傳送給 Bot：<br /><code>/bind {_esc(bind_code_out)}</code></div>'
            if bind_code_out
            else ""
        )

        sim_link = (
            '<a class="btn btn-ghost btn-sm" href="/simulator">🧪 Bot 模擬器</a>'
            if settings.enable_simulator
            else ""
        )

        initial_gid = _esc(inspected_group.id) if inspected_group else ""

        return _page_shell(
            "使用者前台",
            f"""
            <div class="card">
              <div class="topbar">
                <div>
                  <h1>👤 {_esc(user.display_name)} <span style="font-size:15px;color:var(--muted);">@{_esc(user.username)}</span></h1>
                  <p>在這裡指定你的目前使用群組、查看群組成員，並同步管理 LINE / Slack 跨平台登入狀態。</p>
                </div>
                <div class="actions">
                  <form method="post" action="/auth/generate-code" style="margin:0;">
                    <button type="submit" class="btn btn-sm">🔗 產生 LINE/Slack 綁定碼</button>
                  </form>
                  {sim_link}
                  <a class="btn btn-ghost btn-sm" href="/admin">🛠️ 管理後台</a>
                  <form method="post" action="/auth/logout" style="margin:0;">
                    <button type="submit" class="btn btn-danger btn-sm">登出</button>
                  </form>
                </div>
              </div>
              {notice}
              {code_banner}
            </div>

            <div class="portal-grid">
              <!-- Left Column: Group Selector + Create/Join + Platforms -->
              <div style="display:flex;flex-direction:column;gap:18px;">
                <div class="card">
                  <h2>🏷️ 我的群組（點擊指定目前群組）</h2>
                  <p class="muted">在 LINE / Slack 使用 <code>/message {{姓名}} 對話內容</code> 時，會自動套用你指定的「★ 目前群組」。</p>
                  <div class="list">{group_rows}</div>
                </div>

                <div class="card">
                  <div class="grid2">
                    <form method="post" action="/auth/groups/create">
                      <h3>＋ 開新群組</h3>
                      <label>群組名稱</label>
                      <input name="name" required placeholder="例如：公司群" />
                      <label>預設 Skill 模式</label>
                      <select name="default_mode">
                        <option value="workplace">workplace（職場去噪）</option>
                        <option value="dating">dating（直男救星）</option>
                        <option value="auto">auto（自動路由）</option>
                      </select>
                      <button type="submit">建立並指定</button>
                    </form>
                    <form method="post" action="/auth/groups/join">
                      <h3>🔑 加入既有群組</h3>
                      <label>輸入群組 ID</label>
                      <input name="group_id" required placeholder="例如：grp_1a2b3c4d" />
                      <button type="submit">加入並指定</button>
                    </form>
                  </div>
                </div>

                <div class="card">
                  <h2>🔗 已綁定聊天平台</h2>
                  <div class="list">{id_rows}</div>
                </div>
              </div>

              <!-- Right Column: Selected Group Members & Targets Inspector -->
              <div class="card" id="group-detail-card">
                <h2>👥 群組人員與對話對象</h2>
                <div id="group-detail-body" class="muted">點選左側任一群組的「查看人員」，即可檢視群組成員與對象紀錄。</div>
              </div>
            </div>

            <script>
              function esc(s){{return String(s??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');}}
              async function loadGroupDetail(groupId){{
                const body = document.getElementById('group-detail-body');
                if(!groupId){{ body.innerHTML = '<p class="muted">請先建立或加入一個群組。</p>'; return; }}
                body.innerHTML = '<p class="muted">⏳ 正在載入群組人員…</p>';
                try {{
                  const res = await fetch(`/auth/api/groups/${{encodeURIComponent(groupId)}}`);
                  if(!res.ok) throw new Error('無法載入群組資料');
                  const g = await res.json();
                  const membersHtml = g.members.map(m => {{
                    const pBadges = m.platforms.length
                      ? m.platforms.map(p => `<span class="badge ${{esc(p)}}">${{esc(p.toUpperCase())}}</span>`).join(' ')
                      : '<span class="muted">僅網頁</span>';
                    const roleBadge = m.role === 'owner' ? '<span class="badge ok">建立者</span>' : '<span class="badge">成員</span>';
                    return `<div class="row">
                      <div><strong>${{esc(m.display_name)}}</strong> <span class="muted">@${{esc(m.username)}}</span></div>
                      <div class="actions">${{roleBadge}} ${{pBadges}}</div>
                    </div>`;
                  }}).join('');

                  const targetsHtml = g.targets.length
                    ? g.targets.map(t => `<div class="row"><span>📇 <strong>${{esc(t.target_name)}}</strong></span><span class="muted">累計 ${{t.turn_count}} 輪記憶</span></div>`).join('')
                    : '<p class="muted">此群組尚無對象紀錄。回到 LINE/Slack 輸入 <code>/message 王主管 你這份簡報再想想</code> 即可開始！</p>';

                  body.innerHTML = `
                    <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;margin-bottom:12px;">
                      <div>
                        <h3 style="margin:0;">${{esc(g.name)}}</h3>
                        <div class="muted">群組 ID：<code>${{esc(g.id)}}</code> · 預設模式：<code>${{esc(g.default_mode)}}</code></div>
                      </div>
                      <button type="button" class="btn btn-ghost btn-sm" onclick="navigator.clipboard.writeText('${{esc(g.id)}}');this.textContent='已複製 ID ✓';">複製群組 ID</button>
                    </div>
                    <h3 style="font-size:14px;margin-top:14px;">群組人員（共 ${{g.members.length}} 人）</h3>
                    <div class="list">${{membersHtml}}</div>
                    <h3 style="font-size:14px;margin-top:18px;">群組內對象脈絡（/message {{姓名}}）</h3>
                    <div class="list">${{targetsHtml}}</div>
                  `;
                }} catch(err) {{
                  body.innerHTML = `<div class="banner err">${{esc(err.message)}}</div>`;
                }}
              }}
              const initialGid = "{initial_gid}";
              if(initialGid) loadGroupDetail(initialGid);
            </script>
            """,
            wide=True,
        )

    @router.get("/api/groups/{group_id}")
    def user_group_detail_api(
        group_id: str,
        request: Request,
        db: Session = Depends(get_db),
    ) -> dict[str, Any]:
        """Protected API allowing a group member to view that group's members & targets."""
        user = current_user(request, db)
        if not user:
            raise HTTPException(status_code=401, detail="請先登入")

        membership = db.scalar(
            select(GroupMember).where(
                GroupMember.group_id == group_id,
                GroupMember.user_id == user.id,
            )
        )
        if not membership:
            raise HTTPException(status_code=403, detail="你不是該群組的成員")

        group = db.get(Group, group_id)
        if not group:
            raise HTTPException(status_code=404, detail="找不到該群組")

        members_raw = group_service.list_group_members(db, group.id)
        member_ids = [u.id for u, _ in members_raw]
        identities = list(
            db.scalars(
                select(PlatformIdentity).where(PlatformIdentity.user_id.in_(member_ids))
            ).all()
        )
        platforms_by_user: dict[str, list[str]] = {}
        for ident in identities:
            platforms_by_user.setdefault(ident.user_id, []).append(ident.platform)

        targets = memory_service.list_targets(db, group.id)
        return {
            "id": group.id,
            "name": group.name,
            "default_mode": group.default_mode,
            "is_active": user.active_group_id == group.id,
            "members": [
                {
                    "user_id": u.id,
                    "username": u.username,
                    "display_name": u.display_name,
                    "role": role,
                    "platforms": platforms_by_user.get(u.id, []),
                }
                for u, role in members_raw
            ],
            "targets": [
                {
                    "target_name": t.target_name,
                    "turn_count": t.turn_count,
                    "last_message_at": t.last_message_at.isoformat(),
                }
                for t in targets
            ],
        }

    @router.post("/groups/{group_id}/select")
    def web_select_group(
        group_id: str,
        request: Request,
        db: Session = Depends(get_db),
    ) -> RedirectResponse:
        user = current_user(request, db)
        if not user:
            return RedirectResponse(url="/auth", status_code=303)
        try:
            group = group_service.switch_group(db, user, group_id)
            return RedirectResponse(
                url=f"/auth?{urlencode({'msg': f'已指定目前群組為「{group.name}」', 'inspect': group.id})}",
                status_code=303,
            )
        except ValueError as exc:
            return RedirectResponse(url=f"/auth?{urlencode({'err': str(exc)})}", status_code=303)

    @router.post("/identities/{identity_id}/unlink")
    def web_unlink_own_identity(
        identity_id: int,
        request: Request,
        db: Session = Depends(get_db),
    ) -> RedirectResponse:
        user = current_user(request, db)
        if not user:
            return RedirectResponse(url="/auth", status_code=303)
        ident = db.get(PlatformIdentity, identity_id)
        if ident and ident.user_id == user.id:
            platform_name = ident.platform.upper()
            db.delete(ident)
            db.commit()
            return RedirectResponse(
                url=f"/auth?{urlencode({'msg': f'已解除 {platform_name} 綁定'})}",
                status_code=303,
            )
        return RedirectResponse(url=f"/auth?{urlencode({'err': '找不到該綁定項目'})}", status_code=303)

    @router.get("/bind/{code}", response_class=HTMLResponse)
    def bind_page(
        code: str,
        request: Request,
        err: str | None = None,
        db: Session = Depends(get_db),
    ) -> HTMLResponse:
        token = auth_service.get_valid_token(db, code, "bot_to_web")
        if not token:
            return _page_shell(
                "綁定連結失效",
                '<div class="card"><div class="banner err">此綁定連結已過期或已被使用。請回到 LINE / Slack 重新輸入 <code>/login</code> 取得新連結。</div></div>',
            )

        user = current_user(request, db)
        notice = f'<div class="banner err">{_esc(err)}</div>' if err else ""
        platform_name = (token.platform or "BOT").upper()

        if user:
            return _page_shell(
                "確認綁定平台",
                f"""
                <div class="card">
                  <h1>🔗 確認綁定 {_esc(platform_name)}</h1>
                  {notice}
                  <p>目前網頁已登入帳號：<strong>{_esc(user.display_name)}（@{_esc(user.username)}）</strong></p>
                  <p>將把你的 {_esc(platform_name)} ID <code>{_esc(token.platform_user_id)}</code> 連結到此帳號，之後即可在 {_esc(platform_name)} 直接使用 <code>/message {{姓名}} 對話內容</code>。</p>
                  <form method="post" action="/auth/bind/{_esc(token.code)}/confirm">
                    <button type="submit">✅ 確認綁定到此帳號</button>
                  </form>
                </div>
                """,
            )

        oauth_html = _build_oauth_buttons(settings, bind_code=token.code)
        return _page_shell(
            f"登入並綁定 {platform_name}",
            f"""
            <div class="card">
              <h1>🔗 登入以啟用 {_esc(platform_name)} Bot</h1>
              <p>正在綁定 <strong>{_esc(platform_name)}</strong>（ID: <code>{_esc(token.platform_user_id)}</code>）。登入既有帳號即可跨平台同步團體與記憶，或註冊一個新帳號。</p>
              {notice}
              {oauth_html}
            </div>
            <div class="grid2">
              <div class="card">
                <h2>登入既有帳號並綁定</h2>
                <form method="post" action="/auth/login">
                  <input type="hidden" name="bind_code" value="{_esc(token.code)}" />
                  <label>帳號</label>
                  <input name="username" required />
                  <label>密碼</label>
                  <input name="password" type="password" required />
                  <button type="submit">登入並綁定</button>
                </form>
              </div>
              <div class="card">
                <h2>註冊新帳號並綁定</h2>
                <form method="post" action="/auth/register">
                  <input type="hidden" name="bind_code" value="{_esc(token.code)}" />
                  <label>帳號 (3~32 碼英數)</label>
                  <input name="username" required />
                  <label>顯示名稱</label>
                  <input name="display_name" required />
                  <label>密碼 (至少 6 碼)</label>
                  <input name="password" type="password" required minlength="6" />
                  <button type="submit">註冊並綁定</button>
                </form>
              </div>
            </div>
            """,
        )

    @router.post("/login")
    def post_login(
        request: Request,
        username: str = Form(...),
        password: str = Form(...),
        bind_code: str = Form(default=""),
        db: Session = Depends(get_db),
    ) -> RedirectResponse:
        user = auth_service.authenticate_user(db, username, password)
        if not user:
            target = (
                f"/auth/bind/{bind_code}?{urlencode({'err': '帳號或密碼錯誤'})}"
                if bind_code
                else f"/auth?{urlencode({'err': '帳號或密碼錯誤'})}"
            )
            return RedirectResponse(url=target, status_code=303)

        msg = "登入成功！"
        if bind_code.strip():
            try:
                identity = auth_service.consume_bot_to_web_token(db, bind_code, user)
                msg = f"登入並成功綁定 {identity.platform.upper()}！現在可以回到聊天室使用 /message 指令。"
            except ValueError as exc:
                return RedirectResponse(url=f"/auth?{urlencode({'err': str(exc)})}", status_code=303)

        is_https = (
            request.url.scheme == "https"
            or request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower() == "https"
        )
        resp = RedirectResponse(url=f"/auth?{urlencode({'msg': msg})}", status_code=303)
        resp.set_cookie(
            SESSION_COOKIE,
            sign_session_cookie(user.id, settings.secret_key),
            httponly=True,
            secure=is_https,
            samesite="lax",
            max_age=86400 * 7,
        )
        return resp

    @router.post("/register")
    def post_register(
        request: Request,
        username: str = Form(...),
        display_name: str = Form(...),
        password: str = Form(...),
        bind_code: str = Form(default=""),
        db: Session = Depends(get_db),
    ) -> RedirectResponse:
        try:
            user = auth_service.register_user(db, username, display_name, password)
        except ValueError as exc:
            target = (
                f"/auth/bind/{bind_code}?{urlencode({'err': str(exc)})}"
                if bind_code
                else f"/auth?{urlencode({'err': str(exc)})}"
            )
            return RedirectResponse(url=target, status_code=303)

        msg = "帳號建立成功！"
        if bind_code.strip():
            try:
                identity = auth_service.consume_bot_to_web_token(db, bind_code, user)
                msg = f"註冊並成功綁定 {identity.platform.upper()}！現在可以回到聊天室建立團體並使用 /message。"
            except ValueError as exc:
                return RedirectResponse(url=f"/auth?{urlencode({'err': str(exc)})}", status_code=303)

        is_https = (
            request.url.scheme == "https"
            or request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower() == "https"
        )
        resp = RedirectResponse(url=f"/auth?{urlencode({'msg': msg})}", status_code=303)
        resp.set_cookie(
            SESSION_COOKIE,
            sign_session_cookie(user.id, settings.secret_key),
            httponly=True,
            secure=is_https,
            samesite="lax",
            max_age=86400 * 7,
        )
        return resp

    @router.post("/bind/{code}/confirm")
    def confirm_bind(
        code: str,
        request: Request,
        db: Session = Depends(get_db),
    ) -> RedirectResponse:
        user = current_user(request, db)
        if not user:
            return RedirectResponse(url=f"/auth/bind/{code}", status_code=303)
        try:
            identity = auth_service.consume_bot_to_web_token(db, code, user)
        except ValueError as exc:
            return RedirectResponse(url=f"/auth?{urlencode({'err': str(exc)})}", status_code=303)
        msg = f"已成功綁定 {identity.platform.upper()}！現在可回到聊天室輸入 /group create 或 /message。"
        return RedirectResponse(url=f"/auth?{urlencode({'msg': msg})}", status_code=303)

    @router.post("/generate-code")
    def generate_code(request: Request, db: Session = Depends(get_db)) -> RedirectResponse:
        user = current_user(request, db)
        if not user:
            return RedirectResponse(url="/auth", status_code=303)
        token = auth_service.create_web_to_bot_token(db, user.id)
        return RedirectResponse(
            url=f"/auth?{urlencode({'bind_code_out': token.code})}", status_code=303
        )

    @router.post("/groups/create")
    def web_create_group(
        request: Request,
        name: str = Form(...),
        default_mode: str = Form(default="auto"),
        db: Session = Depends(get_db),
    ) -> RedirectResponse:
        user = current_user(request, db)
        if not user:
            return RedirectResponse(url="/auth", status_code=303)
        try:
            group = group_service.create_group(db, user, name=name, default_mode=default_mode)  # type: ignore[arg-type]
            return RedirectResponse(
                url=f"/auth?{urlencode({'msg': f'已建立並指定群組「{group.name}」（ID: {group.id}）', 'inspect': group.id})}",
                status_code=303,
            )
        except ValueError as exc:
            return RedirectResponse(url=f"/auth?{urlencode({'err': str(exc)})}", status_code=303)

    @router.post("/groups/join")
    def web_join_group(
        request: Request,
        group_id: str = Form(...),
        db: Session = Depends(get_db),
    ) -> RedirectResponse:
        user = current_user(request, db)
        if not user:
            return RedirectResponse(url="/auth", status_code=303)
        try:
            group, _ = group_service.join_group(db, user, group_id=group_id)
            return RedirectResponse(
                url=f"/auth?{urlencode({'msg': f'已加入並指定群組「{group.name}」', 'inspect': group.id})}",
                status_code=303,
            )
        except ValueError as exc:
            return RedirectResponse(url=f"/auth?{urlencode({'err': str(exc)})}", status_code=303)

    @router.post("/logout")
    def web_logout() -> RedirectResponse:
        resp = RedirectResponse(url="/auth?msg=已登出使用者前台", status_code=303)
        resp.delete_cookie(SESSION_COOKIE)
        return resp

    @router.get("/oauth/line")
    def start_line_oauth(bind_code: str = "") -> RedirectResponse:
        state = sign_oauth_state({"bind_code": bind_code, "provider": "line"}, settings.secret_key)
        redirect_uri = f"{settings.app_base_url.rstrip('/')}/auth/oauth/line/callback"
        params = urlencode(
            {
                "response_type": "code",
                "client_id": settings.line_login_channel_id,
                "redirect_uri": redirect_uri,
                "state": state,
                "scope": "profile openid",
            }
        )
        return RedirectResponse(
            url=f"https://access.line.me/oauth2/v2.1/authorize?{params}", status_code=302
        )

    @router.get("/oauth/slack")
    def start_slack_oauth(bind_code: str = "") -> RedirectResponse:
        state = sign_oauth_state({"bind_code": bind_code, "provider": "slack"}, settings.secret_key)
        redirect_uri = f"{settings.app_base_url.rstrip('/')}/auth/oauth/slack/callback"
        params = urlencode(
            {
                "response_type": "code",
                "client_id": settings.slack_client_id,
                "redirect_uri": redirect_uri,
                "state": state,
                "user_scope": "identity.basic",
            }
        )
        return RedirectResponse(
            url=f"https://slack.com/oauth/v2/authorize?{params}", status_code=302
        )

    return router

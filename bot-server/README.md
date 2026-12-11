# bot-server — 講人話（talk-human）多平台 Bot（FastAPI + MariaDB）

支援 **LINE**、**Slack** 跨平台統一帳號登入、**團體分群（`group_id`，如公司群）** 與 **按對象 `{姓名}` 隔離的短期滑動記憶**，並直接共用根目錄 `../shared/skills/*.md` 與 `../shared/schema.json`。

## 核心流程

1. **強制登入／跨平台綁定**：
   - 任何尚未綁定帳號的使用者在 LINE / Slack 輸入 `/message ...` 時，Bot 會先回傳 10 分鐘一次性登入連結（`/auth/bind/{code}`）。
   - 使用者點擊連結後可註冊或登入統一帳號（也支援設定 LINE Login / Slack OAuth2）；同一人同時綁定 LINE 與 Slack 後，兩端共用相同團體與對話記憶。
   - 亦支援反向流程：先在網頁 `/auth` 登入並產生 8 碼綁定碼，再於聊天室傳送 `/bind <綁定碼>`。
2. **團體分群（Groups）**：
   - 開新團體：`/group create 公司群 workplace`（自動產生可分享的 `grp_xxxxxxxx`）
   - 加入既有團體：`/group join grp_xxxxxxxx`
   - 切換目前團體：`/group use 公司群`（或填團體 ID）
3. **按對象 `{姓名}` 解析潛台詞**：
   - `/message {姓名} 對話內容`：自動載入該團體中 `{姓名}` 最近 `5 ~ 10` 輪的滑動記憶，套用對應 Skill 輸出統一 4 段情報簡報。
   - `/me {姓名} 我方回覆`：把你回給對方的話存入記憶，讓下一輪解讀不斷章取義。

## 本機 MariaDB 快速啟動

### 1. 建立虛擬環境並安裝依賴
```powershell
cd bot-server
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. 設定 `.env`（連接本機 MariaDB）
```powershell
Copy-Item .env.example .env
```
編輯 `.env` 中的 `DATABASE_URL`（填入你的本機 MariaDB 帳密）：
```env
DATABASE_URL=mysql+pymysql://root:你的密碼@127.0.0.1:3306/subtext_bot?charset=utf8mb4
```
> 預設 `AI_PROVIDER=demo`（免 API Key 即可跑完整流程）；欲啟用真實 AI，改成 `AI_PROVIDER=gemini` 或 `groq` 並填入對應 Key。

### 3. 自動建立 MariaDB 資料庫與資料表
```powershell
python scripts/init_db.py
```
此腳本會自動建立 `utf8mb4` 編碼的 `subtext_bot` 資料庫與 7 張資料表：
- `users`（跨平台統一帳號）
- `platform_identities`（LINE / Slack 等平台身份綁定）
- `login_tokens`（一次性登入／綁定碼）
- `groups`（團體資訊與預設 Skill 模式）
- `group_members`（團體成員關係）
- `message_turns`（按 `group_id + target_name` 隔離的對話滑動視窗紀錄）
- `system_settings`（管理後台熱設定持久化，所有密鑰欄位自動以 Fernet 加密儲存）

### 4. 啟動 FastAPI 伺服器
```powershell
uvicorn app.main:app --reload --port 8000
```
啟動後可直接開啟：
- **🛠️ 本機管理後台**：`http://127.0.0.1:8000/admin`（監控所有登入人與群組、管理成員、熱設定 LINE Bot / Slack / AI 模型與視窗，預設管理員密碼見 `.env` 的 `ADMIN_PASSWORD`）
- **🌐 使用者前台**：`http://127.0.0.1:8000/portal`（登入／註冊、LINE / Slack 綁定、一鍵指定目前群組、查看群組人員與對象脈絡）
- **🧪 本機測試模擬器**：`http://127.0.0.1:8000/simulator`
- OpenAPI 文件：`http://127.0.0.1:8000/docs`

## Webhook 端點（對接 LINE / Slack）

| 平台 | 用途 | 端點 |
| --- | --- | --- |
| LINE | Messaging API Webhook | `POST /webhooks/line` |
| LINE | LINE Login OAuth Callback | `GET /auth/oauth/line/callback` |
| Slack | Events API Webhook | `POST /webhooks/slack/events` |
| Slack | Slash Commands（`/message`、`/group`、`/login`…） | `POST /webhooks/slack/commands` |
| Slack | OAuth v2 Callback | `GET /auth/oauth/slack/callback` |

## 常用指令一覽

- `/login`、`/bind <綁定碼>`、`/whoami`、`/logout`
- `/group create <名稱> [auto|workplace|dating]`
- `/group join <團體ID>`、`/group use <團體ID或名稱>`、`/group list`、`/group mode <模式>`、`/group members`
- `/message {姓名} 對話內容`
- `/me {姓名} 我方回覆`
- `/targets`、`/history {姓名}`、`/clear {姓名}`、`/help`

## 執行自動化測試
```powershell
pytest -v
```

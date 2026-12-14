# 講人話 Bot · LINE / Slack / Telegram / Messenger

## 隔離試玩

使用 Python 3.11 以上，在專案根目錄開 PowerShell。

```powershell
Set-Location bot-server
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts/playground.py
```

打開 [模擬器](http://127.0.0.1:8010/simulator)。兩個帳號已綁好四個平台。選 Telegram，點 **Alice** 後傳 `/pair invite`。再選 Messenger，點 **Bob**，送出含邀請碼的 `/pair join`。切回 Telegram 的 Alice 試 `/relay`、`/send`。也可以開兩個分頁各自操作。模擬器在送出方顯示收件結果，不推送給真人。關閉程序後移除暫存資料庫。它不載入正式 `.env`。

## 自架

### Docker Compose

在專案根目錄執行 `docker compose up --build -d`。首次啟動會在專用資料卷產生隨機憑證與 SQLite 資料庫。只在自己的終端機讀取初始管理密碼，不要分享輸出。

```sh
docker compose exec bot grep '^ADMIN_PASSWORD=' /data/.env
docker compose ps
```

開啟 [後台](http://127.0.0.1:8000/admin) 修改密碼、設定公開 HTTPS 網址與平台憑證。[前台](http://127.0.0.1:8000/portal) 供個人帳號管理。預設只綁定本機，公開 webhook 時使用 HTTPS 反向代理並限制管理入口。容器不會讀取主機的 `bot-server/.env`。可以透過 Compose 的 environment 傳入 `DATABASE_URL` 改用 MariaDB，請確保資料庫已建立。`docker compose down` 停機並保留資料卷。

### Python

沿用前面的虛擬環境，在 `bot-server` 下執行以下指令。

```powershell
.\.venv\Scripts\python.exe scripts/init_env.py
.\.venv\Scripts\python.exe scripts/init_db.py
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
```

- `init_env.py` 只在檔案不存在時寫入隨機的 `SECRET_KEY` 與 `ADMIN_PASSWORD`。預設為 SQLite。若改用 MariaDB，請在初始化資料庫前依照 [.env.example](.env.example) 修改 `DATABASE_URL`。
- `ENABLE_SIMULATOR=false` 為預設。開啟時僅限回送位址連線，模擬器可以指定帳號，請勿經代理公開。建議優先使用隔離試玩。
- 推論可選 `AI_PROVIDER=demo`、`gemini`、`groq`。雲端模式會送出要處理的文字。後台保存的設定可覆蓋環境值。

### 從舊版升級

新版啟動會拒絕舊範例金鑰、短於 32 字元的 `SECRET_KEY` 或短於 10 字元的 `ADMIN_PASSWORD`。升級前先備份資料庫和 `.env`，關閉模擬器，確認資料庫連線仍指向原位置。**不要直接覆蓋已有加密設定的金鑰**。更換金鑰會使 Cookie 失效，並使舊加密資料無法用新金鑰解開。請先保留原始平台與模型憑證，停止舊服務後再更換，並於後台重填加密設定。已在後台改過的管理密碼優先於 `.env`。

啟動時會自動建立 `relay_seats` 和 `webhook_receipts`。舊訊息不需搬移，依原有 `user_id` 分開查詢。同帳號的已綁定平台共用私人記憶，同團體的其他人不再看到或清除你的記錄。

## 接上平台

先在後台填入對外的 `APP_BASE_URL`。憑證均由自架者設定，請勿提交至 Git。

| 功能 | 端點與設定 |
| --- | --- |
| LINE Messaging API | `POST /webhooks/line`，需要 `LINE_CHANNEL_SECRET` 和 `LINE_CHANNEL_ACCESS_TOKEN`。回覆使用 Reply API，傳話使用 [Push API](https://developers.line.biz/en/reference/messaging-api/#send-push-message)。兩人先加 Bot 好友並私訊。 |
| Slack | `POST /webhooks/slack/events` 訂閱 `message.im` 及 `app_mention`，`POST /webhooks/slack/commands` 接收已註冊的斜線指令。使用 `SLACK_SIGNING_SECRET` 與 `SLACK_BOT_TOKEN`，授權 `chat:write`、`im:write`、`im:history`、`app_mentions:read`，使用 Slash Commands 時再加 `commands`。傳話會[開啟私訊](https://docs.slack.dev/reference/methods/conversations.open/)再[傳送](https://docs.slack.dev/reference/methods/chat.postMessage/)。 |
| Telegram | `POST /webhooks/telegram`，支援私訊和群組旁白。設定方式見下方。 |
| Facebook Messenger | `GET /webhooks/messenger` 驗證端點，`POST /webhooks/messenger` 接收粉專文字私訊。 |
| 選用網頁登入 | `GET /auth/oauth/line/callback` 與 `GET /auth/oauth/slack/callback`，各平台另需 OAuth 設定。 |

私訊 `/login` 取得 10 分鐘登入連結，或先在前台產生 8 碼綁定碼後私訊 `/bind <碼>`。用 `/whoami` 核對身分。`/logout` 解除綁定並結束配對。

### Telegram

1. 向 [@BotFather](https://t.me/BotFather) 傳送 `/newbot`。將 Token 和使用者名稱（不含 @）填入後台「聊天平台」的 Telegram 欄位，或設定 `TELEGRAM_BOT_TOKEN`、`TELEGRAM_BOT_USERNAME`。
2. 用 `python -c "import secrets; print(secrets.token_urlsafe(32))"` 另產生一組 `TELEGRAM_WEBHOOK_SECRET`。設定公開 HTTPS 的 `APP_BASE_URL` 並儲存。按「註冊 Telegram Webhook」，核對網址後確認。這會取代該 Bot 原本的 Webhook，僅訂閱 `message`。變更網址或驗證密鑰時需重新註冊。參考 [setWebhook](https://core.telegram.org/bots/api#setwebhook)。
3. 先私訊 `/start`、`/login`。把 Bot 加進群組，輸入 `/roast@YourBot 改天約`，將 `YourBot` 換成實際名稱。建議保留 [Privacy Mode](https://core.telegram.org/bots/faq#what-messages-will-my-bot-get)，明確指定 Bot。收到以 `@YourBot` 開頭的文字時也可做單句降溫。一般聊天、其他 Bot、編輯事件和群組裡的私人指令會略過。

### Facebook Messenger

1. 在 Meta 開發者後台建立 App 並連結 Facebook 粉專，取得 [`pages_messaging` 權限與粉專存取權杖](https://developers.facebook.com/documentation/business-messaging/messenger-platform/get-started)。本服務一次對應一個粉專，僅支援使用者與粉專之間的文字私訊。
2. 在後台儲存 `MESSENGER_PAGE_ID`、`MESSENGER_PAGE_ACCESS_TOKEN`、`MESSENGER_APP_SECRET`。另產生獨立的 `MESSENGER_VERIFY_TOKEN` 供首次驗證使用。
3. 在 [Meta Webhooks](https://developers.facebook.com/documentation/business-messaging/messenger-platform/webhooks) 填入 `https://你的網域/webhooks/messenger` 和同一組 Verify Token，讓粉專訂閱 `messages`。先用 App 角色帳號私訊粉專 `/login`。要開放給一般使用者，需通過 App Review 取得 Advanced Access。
4. 本專案採用 [24 小時一般訊息時限](https://developers.facebook.com/documentation/business-messaging/messenger-platform/send-messages)。到期時會擋下傳話，請收件人先私訊粉專文字，例如 `/pair`。若預覽仍有效，送件人可再輸入原本的 `/send` 確認。系統不會自動補送。

兩個端點均先驗證來源，再交由背景工作處理。Telegram 驗證 Webhook Secret，Messenger 以 App Secret 驗證原始請求的 HMAC。事件表只記錄雜湊識別碼和時間，用來防止重複處理及判斷 Messenger 回覆期限。超過兩天的資料會在處理新事件時清除。部署時避免在代理或應用日誌留下含權杖的網址。背景工作在服務重啟時可能中斷，若未收到回覆請先核對狀態。

## 和平傳聲筒

1. 在想收件的平台私訊 `/pair invite`，將一次性邀請碼私下交給對方。有效期 10 分鐘。
2. 對方輸入 `/pair join <邀請碼>`。一個帳號限一組配對。不必建立團體。雙方先用 `/pair` 確認對象。
3. 私訊 `/relay 內容` 或 `/relay --polite 內容`。風格可用 `neutral`、`polite`、`corporate`、`robot`、`cat`。上限 1500 字。核對稿件和收件帳號，若不合適就 `/cancel` 或重新 `/relay`。
4. 用 `/send <確認碼>` 傳送最新預覽。確認碼限用一次，5 分鐘有效。若送達不明，請先與對方確認，系統不自動重送。
5. 任一人可 `/unpair`，撤銷邀請、配對及雙方草稿。

Bot 不將傳話寫入分析歷史。資料庫暫存加密預覽，送出、取消或解除配對時移除。過期項目在下次傳話指令時清理。平台本身仍可能保留私訊。`/rewrite [--風格] 內容` 只改寫給自己看。

## 群組旁白與私人分析

- **語言偏好**　私訊 `/lang en` 或 `/lang zh-TW`，登入前也能用。偏好以平台和平台使用者 ID 分開保存在 `locale_preferences`，登出後仍保留。`/lang auto` 會刪除偏好，依訊息判斷。純指令使用預設語言。前台、後台及模擬器可在頁首切換語言。隔離試玩預設用 8010 埠，也能用 `python scripts/playground.py --port 8011` 另開。
- **旁白口味**　`/roast --en 改天約` 與 `/roast --zh 改天約` 只指定這一次的旁白。改寫跟隨原話語言，解讀依個人偏好。若使用 Slack 斜線指令，請一併註冊 `/lang`，也能直接在私訊使用。
- **離線玩法**　`/peace 你到底在說什麼？！` 看用字分數。試試 `/popcorn 五家都不要？｜五家都是拉麵！`、`/office 你再想想`、`/culture 改天約`。可指定 `--en`、`--zh`，群組內公開回覆。吃瓜指令要明確給兩句，用 `|`、`｜` 或換行隔開，完全不取用私人歷史。
- **今日和平貢獻**　私訊 `/today` 查看個人次數。確認送出、平台受理或模擬成功且分數有提高才加一，台北時間午夜換日。啟動時自動建立 `daily_peace` 表，以帳號和模擬狀態分開記最後計數日與次數。分數和旁白都不會寄給收件人。
- **公開旁白**　LINE 群組用 `/translate 內容` 或 `@講人話 內容`，Slack 頻道先 @ Bot 再輸入指令或文字。支援 `/translate` 降溫、`/corporate` 主管風、`/explain` 單句解讀、`/roast` 離線吐槽。僅回應已呼叫的單句，不載入私人歷史。群組內發出的原話已經公開，想隱藏原話請改用雙方私訊。Slack Slash Commands 的回覆僅對呼叫者顯示。
- **私人記憶**　`/group create 公司群 workplace`、`/group join <ID>`、`/group use <ID或名稱>`、`/group list`、`/group members`、`/group mode <情境>`。只有建立者能改預設情境，`/help` 列出可用情境。
- **多輪解讀**　`/message 王主管 你再想想` 加入一則收到的訊息並分析。`/me 王主管 我會先確認範圍` 只記錄自己說過的話。`/targets`、`/history 王主管`、`/clear 王主管` 分別列出、查看及清除個人紀錄。資料庫保存原文與簡報，送入模型時只取最近 5～10 筆前文。

測試指令為 `python -m pytest -q`。使用獨立 SQLite 與模擬傳輸，不需要真實平台憑證。

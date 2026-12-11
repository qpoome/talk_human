# 🗣️ 講人話（talk-human）

> **把職場情勒、主管甩鍋、曖昧反話，一鍵翻譯成客觀好懂的「人話」與高情商回覆。**
> 透過「動態 Skill 規則庫 + 滑動視窗短期記憶」，將情緒雜訊還原成直指核心意圖的情報簡報。

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)

> **☕ Side Project 佛系維護聲明**
> 本專案為作者業餘興趣開發的開源小玩具，採 MIT 授權免費分享。
> 歡迎自由 **Fork 自架**、開啟 GitHub Pages 試玩，或提交 PR 貢獻新的 `shared/skills/*.md` 情境規則；但作者平時有正職，**不保證即時回覆 Issue 或提供託管服務**，敬請見諒！

---

## 核心情境

1. **💼 職場去噪模式（Workplace Denoise）**：過濾主管／同事的情緒勒索、指責與焦慮傳導，只保留「具體任務（Action Item）」與「真實急迫度」。
2. **💘 直男救星模式（Dating Subtext）**：解碼含蓄、反話、傲嬌或丟球訊息背後的「真實好感訊號」與「建議接球行動」。
3. **✨ 自動情境路由（Auto Router）**：依據短期對話上下文，自動透過 `shared/skills/router.md` 判斷應套用的 Skill。

## 極簡三件套架構

不依賴肥大的 RAG 或複雜 Agent 迴圈，僅由三個核心模組驅動：

1. **短期記憶上下文（Sliding Window）**：保留最近 `5 ~ 10` 輪對話紀錄（支援「對方／我方」雙向紀錄），避免單句斷章取義。
2. **動態 Skill 規則庫（`shared/skills/*.md`）**：不同場景的判斷邏輯抽離為獨立 Markdown 檔案，所有端點共用單一規則來源與 `shared/schema.json` 輸出規範。
3. **統一推理引擎（Hybrid Engine）**：
   - **⚡ Demo 試玩模式**：免填 API Key，內建經典多輪範例立即體驗。
   - **✨ Gemini Flash / 🚀 Groq**：使用免費額度高速雲端推論。
   - **🧠 WebLLM（僅 `web-local`）**：透過瀏覽器 WebGPU 在本地執行開源模型，隱私對話不出本機。

## Monorepo 目錄結構

```text
.
├── LICENSE                    # MIT License
├── .github/workflows/         # GitHub Actions 自動測試 CI + GitHub Pages 部署
├── shared/                    # 三端共用的單一規則來源
│   ├── schema.json            # 統一結構化情報輸出規範
│   └── skills/
│       ├── router.md          # 自動判斷對話情境的分類規則
│       ├── workplace.md       # 職場去噪 Skill 規則
│       └── dating.md          # 曖昧潛台詞解碼 Skill 規則
├── web-local/                 # [已完成] Vite + Vanilla TypeScript 純前端雙引擎版
├── bot-server/                # [已完成] Python FastAPI (LINE / Slack 跨平台登入 + 團體分群 + 本機前後台 + MariaDB)
└── chrome-ext/                # [規劃中] Chrome Extension (Manifest V3)
```

---

## 快速開始

### 1. 純前端網頁版（`web-local`）— 最推薦直接開來玩
需求：Node.js 18+（零後端、零資料庫、可直接部署至 GitHub Pages / Cloudflare Pages）

```bash
cd web-local
npm install
npm run dev
```

- 預設開啟 **Demo 試玩模式**，直接點上方 4 個經典範例即可體驗。
- 切換 **Gemini Flash**、**Groq** 填入免費 API Key（僅存本機瀏覽器 `localStorage`），或切 **WebLLM 本地** 使用本機 WebGPU 推論。
- 專案已內建 `.github/workflows/deploy-pages.yml`：推上 GitHub 後，到 Repo 的 **Settings → Pages → Source 選 GitHub Actions** 即可自動上線免費靜態網頁。

### 2. 多平台 Bot 伺服器（`bot-server`）— LINE / Slack + MariaDB 自架版
需求：Python 3.11+、MariaDB / MySQL

完整建置與指令說明請見 [`bot-server/README.md`](./bot-server/README.md)：
- **跨平台統一帳號**：支援 LINE / Slack 強制登入與帳號綁定，跨平台共用所有團體與記憶。
- **團體分群 & 對象隔離**：支援 `/group create 公司群 workplace`、`/group join <團體ID>`，並在團體內以 `/message {姓名} 對話內容` 為每個對象獨立維護滑動視窗記憶。
- **本機管理後台（`/admin`）**：監控所有登入人員與群組，並直接在網頁熱設定 LINE Bot、Slack App、AI 模型與滑動視窗（持久化於 MariaDB）。
- **使用者前台（`/portal`）**：一鍵指定目前使用群組、查看群組所有人員與對象脈絡、產生跨平台 `/bind` 綁定碼。

---

## 統一情報輸出格式

每次解析均依 `shared/schema.json` 產出結構化簡報：

- **📌 一句話真相**：剝除情緒與修飾後的真實含義。
- **🎯 核心任務／真實意圖**：對方真正要你做的事或背後潛台詞，附具體行動條列。
- **📊 情緒／訊號雷達**：例如 `職場憤怒值 82%`、`甩鍋指數 91%` 或 `曖昧丟球率 94%`。
- **💬 高情商推薦回覆**：提供 2～3 種不同風格（如專業對齊版、佛系保命版、幽默接球版），支援一鍵複製或存入短期記憶延續對話。

## 擴充新場景（Contributing Skills）

歡迎提 PR 在 `shared/skills/` 新增更多生活化場景（例如：長輩群組翻譯機、甲方需求透視鏡、房東／業務話術過濾器）：
1. 參考 `shared/skills/workplace.md` 建立新的 `.md` 規則檔。
2. 確保輸出格式遵守 `shared/schema.json`。
3. 提交 PR 後 GitHub Actions 會自動執行 `web-local` 建置與 `bot-server` 測試檢查。

## License

本專案採用 [MIT License](./LICENSE) 開源授權。

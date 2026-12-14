# 幫忙講人話

## 投稿一句經典對話

複製 [晚餐範例](shared/examples/dinner.json) 到 `shared/examples/<新名稱>.json`。寫一個標題、兩句互相呼應的 `raw` 與 `neutral`。請使用虛構內容，避開可識別個人的細節。原句不可與已有案例重複，每句最多 1500 字。確認改寫保留人稱、日期、數量、否定、拒絕和條件。

網頁會將檔案載入試玩清單。網頁、Bot 和側欄的離線改寫會比對原句。想投稿語氣或常用片語，請看 [relay.json](shared/relay.json) 和 [改寫原則](shared/tasks/relay.md)。

## 新增解讀情境

在 `shared/skills/` 新增一個 Markdown 檔。檔名為英文小寫開頭，可接小寫字母、數字、底線或連字號，總長 1～16 字元。不使用 `auto`、`router`、`schema`、`constructor`。第一行是顯示名稱，其餘描述適用範圍、語氣與限制。例如 `roommates.md` 可寫成下面這樣。

```md
# 室友相處
生活作息、家務與公共空間的協調。區分已約定的事與新請求，不擅自替任何一方承諾分工。detected_mode 固定為 roommates。
```

重啟 Bot、重建網頁與擴充功能即可。清單會填入選單、分類提示和輸出檢查。所有情境共用 [解讀原則](shared/tasks/interpret.md) 與 [簡報格式](shared/schema.json)。離線試玩不執行 Markdown 提示，如需自動分類的關鍵字或單句範例，請另外更新 [demo.json](shared/demo.json)。

## 本機檢查

```sh
cd web-local
npm ci
npm test
npm run build
npm run build:extension
cd ../bot-server
python -m pip install -r requirements.txt
python -m pytest -q
```

PR 請描述新增的情境，附一組預期結果。若改了介面，請用虛構資料截圖。請勿提交 .env、API Key 或真實對話紀錄。

## 在地化與笑點

- 網頁和側欄用 `ui.json`，Bot 訊息用 `bot.json`，帳號入口、模擬器與後台用 `web.json`。請同步更新 [繁中](shared/locales/zh-TW) 與 [英文](shared/locales/en-US) 的鍵名和替換參數。部分介面字串會嵌入 HTML 和 JavaScript，請使用純文字，避免程式碼、引號或標籤。Chrome 的右鍵選單另用 [Chrome 語系檔](chrome-ext/public/_locales)。
- 英文版的例句、語氣、情境與提示放在 [en-US](shared/locales/en-US)。同一情境用相同檔名，台詞可以依文化重寫。繁中替換規則比對字串，英文規則為不分大小寫的正規表示式。
- [共用離線規則](shared/demo.json) 的 `keywords`、`boundary` 和 `cases[].pattern` 會比對兩種語言。新增解讀時，請在 [英文解讀](shared/locales/en-US/demo.json) 補上同一個 `id`。網頁、擴充功能與 Bot 依輸出語言選用相應文字。
- [旁白笑點](shared/humor.json) 依序匹配 `topics`，先命中的優先。每組用同一個跨語言的 `pattern`，再分別寫台式和美式笑點。用 JavaScript 和 Python 都支援的正規表示式，避免複雜巢狀重複匹配。界線判斷優先，吐槽情境就好。

- 在 [peace.json](shared/peace.json) 投稿職場或文化例句。每組有一個跨語言的 `pattern`，以及兩種語言的 `example`、`first`、`second`、`reply`。文化解讀請保留個人和情境差異。`spectator` 的 `a` 與 `b` 必須分別符合兩位說話者，不限先後。新增規則後請跑雙端測試。

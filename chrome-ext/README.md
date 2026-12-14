# 講人話 · Chrome 側欄

使用 Chrome 116 以上的 [Manifest V3 側欄](https://developer.chrome.com/docs/extensions/reference/api/sidePanel)。在專案根目錄執行以下指令。

```sh
cd web-local
npm ci
npm run build:extension
```

到 `chrome://extensions` 開啟開發人員模式，選取「載入未封裝項目」，指向 `chrome-ext/dist`。修改來源後重新建置並在擴充功能頁重新載入。

- 在側欄切換繁體中文或 English，偏好會保留。Chrome 的右鍵選單和浮層跟隨瀏覽器語言。改寫保留原話語言，解讀使用側欄語言。台式與美式吐槽只跑本機規則。
- 點工具列圖示可直接貼上文字。在一般網頁選取文字並按右鍵，可將這句話放入側欄。按下改寫、解讀或吐槽按鈕才會處理。
- 展開「更多離線玩法」可用職場翻譯機、文化翻譯機、世界和平指數和吃瓜群眾。吃瓜時貼上兩句話，以換行或 `|` 分隔。側欄只供預覽，不累計傳話貢獻。
- 右鍵的「在頁面顯示降溫版」只用本機規則，在原頁面浮出可關閉的預覽，30 秒後消失。它不取代網頁原文，不代發訊息。
- 側欄預設離線，選用 Gemini / Groq 時需自行輸入金鑰。金鑰只保留在側欄本次工作階段。文字選取透過 Chrome 的 session storage 暫時交接，不寫入對話記憶。側欄不載入 WebLLM。
- 使用 `activeTab` 和 `scripting` 在使用者主動選取的分頁顯示浮層。`sidePanel`、`contextMenus`、`storage` 用於側欄、右鍵選單和文字交接。兩個 API 網域供選用的雲端推論使用。

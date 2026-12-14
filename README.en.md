# Talk Human · 講人話

[繁體中文](README.md) · English

**For world peace, one text at a time.** Let’s start with dinner.

> “You said ‘anything.’ I named six places. You vetoed all six. What do you want for dinner?!”
>
> 🕊 “None of those six places worked. What would you like for dinner?”

![Two views of the same exchange, with a private joke below the conversation](docs/relay-en.png)

## Try it

Run the web demo with Node.js 20 or later.

```sh
cd web-local
npm ci
npm run dev
```

Open the URL printed by Vite. Choose **English** or **繁體中文** in the header. Add `?lang=en-US` or `?lang=zh-TW` to share a language-specific link. An explicit URL takes precedence over a saved preference, then the browser language.

- **Peace Relay** lets you play both sides on one device. Type a message, preview the calmer version, edit it and confirm. Switch sides on mobile. Refreshing clears the relay. The comparison image includes your original wording.
- **Subtext** separates what someone actually said from what they might have meant. Try “Per my last email” or “It’s fine.” The scores are for fun. You can keep three separate conversations and try sample chats without changing them.
- **Roast the last line** gives you a private aside in either style. Switch between the two voices on the same line. A recognized refusal or request for space gets a reminder to respect it.

## One line, two punchlines

| Bot command | Commentary |
| --- | --- |
| `/roast --en one last game` | One last game. Now in its sixth season. |
| `/roast --zh one last game` | 「最後一場」的續集，打到早餐店阿姨問你「今天一樣嗎？」 |

The Taiwanese joke has you playing until the breakfast shop opens and the owner asks if you want your usual. The US version turns the same promise into a TV series.

Use `/lang en`, `/lang zh-TW` or `/lang auto` in a DM, even before signing in. Each LINE or Slack identity keeps its own preference. Auto mode uses the message language when possible. A one-off `--en` or `--zh` on `/roast` leaves that preference alone.

Rewrites follow the original language. Explanations follow your chosen language. Offline detection treats a message containing Chinese characters as Chinese, so check mixed-language messages carefully. Switching languages leaves existing messages and saved analyses intact.

## Try the bot without a platform account

From the repository root, use Python 3.12 or 3.13 in a virtual environment.

```sh
cd bot-server
python -m venv .venv
# Windows PowerShell
.\.venv\Scripts\Activate.ps1
# macOS or Linux
# source .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/playground.py
```

Open the [local simulator](http://127.0.0.1:8010/simulator?lang=en). Choose LINE and switch between `U_line_alice_001` and `U_line_bob_001`. These accounts use a temporary database. Nothing is delivered externally.

```text
Alice   /pair invite
Bob     /pair join <private invitation code>
Alice   /relay Seriously, why the hell are we meeting?!
Bot     Preview for @bob
        Why are we meeting?
Alice   /send <confirmation code>
```

Only the confirmed draft is relayed. Use `/cancel` to discard it or `/unpair` to stop. In group chats, public commands like `/roast` and `/explain` respond publicly to the supplied line without loading private history. Keep private messages in DMs.

For a self-hosted bot, run `docker compose up --build` at the repository root. Open the [local admin page](http://127.0.0.1:8000/admin?lang=en) and [account portal](http://127.0.0.1:8000/auth?lang=en). See the [platform setup guide in Chinese](bot-server/README.md) for LINE and Slack configuration.

## Chrome side panel

Run `npm run build:extension` in `web-local` after installing dependencies. In Chrome 116 or later, open `chrome://extensions`, enable Developer mode, select **Load unpacked** and choose `chrome-ext/dist`. Paste a sentence or right-click a selection. The two humor buttons always run offline.

## Data and development

The default demo uses local examples and rules. Gemini and Groq receive the message and, for analysis, relevant history when selected. WebLLM runs locally in the web app after a model download. The web app stores analysis history and API keys in browser storage. The extension keeps keys for the current panel session. Read drafts carefully, especially dates, refusals, conditions and promises.

Run `npm test`, `npm run build` and `npm run build:extension` from `web-local`. Run `python -m pytest -q` from `bot-server`.

Contribute fictional examples in [English](shared/locales/en-US/examples) or [Traditional Chinese](shared/examples). Add both takes on a situation to [humor.json](shared/humor.json). Aim jokes at the situation and keep them out of the relay. See the [contribution guide](CONTRIBUTING.md) and [MIT license](LICENSE).

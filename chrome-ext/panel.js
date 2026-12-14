import { rewrite, styles } from '../web-local/src/core/relay';
import { analyzeConversation, GEMINI_MODELS, GROQ_MODELS } from '../web-local/src/core/engine';
import { modes, getSkill } from '../web-local/src/core/skills';
import { SlidingWindowMemory } from '../web-local/src/core/memory';

const get = id => document.getElementById(id);
const source = get('source');
const provider = get('provider');
const status = get('status');
const section = document.querySelector('section');
let revision = 0;
function clearResult() {
  revision++;
  status.textContent = '';
  get('result').textContent = '';
  section.hidden = true;
}
for (const [key, style] of Object.entries(styles)) get('style').add(new Option(style.name, key));
for (const key of modes) get('mode').add(new Option(getSkill(key).title, key));

chrome.windows.getCurrent().then(async win => {
  const key = 'selection-' + win.id;
  function consume(record) {
    if (!record) return;
    chrome.storage.session.remove(key);
    if (Date.now() - record.time > 30000) return;
    clearResult();
    source.value = record.text;
    if (!record.text) status.textContent = '請選取 1500 字以內的文字。';
  }
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === 'session') consume(changes[key]?.newValue);
  });
  consume((await chrome.storage.session.get(key))[key]);
});
provider.onchange = () => {
  get('key').value = '';
  get('credentials').hidden = provider.value === 'demo';
  get('privacy').textContent = provider.value === 'demo'
    ? '使用範例與文字規則，僅在本機運算。'
    : '按下改寫或解讀後，這一句會傳給所選服務。金鑰只在本次側欄保留。';
};
get('form').oninput = clearResult;
get('form').onsubmit = async event => {
  event.preventDefault();
  const input = source.value.trim();
  if (!input) return;
  clearResult();
  const turn = revision;
  const config = {
    provider: provider.value, geminiApiKey: get('key').value, groqApiKey: get('key').value,
    geminiModel: GEMINI_MODELS[0].id, groqModel: GROQ_MODELS[0].id,
  };
  status.textContent = '處理中…';
  const buttons = document.querySelectorAll('button');
  buttons.forEach(btn => btn.disabled = true);
  try {
    const explain = event.submitter?.value === 'explain';
    let result;
    if (explain) {
      const {briefing} = await analyzeConversation(input, new SlidingWindowMemory(5, null), get('mode').value, config);
      result = [briefing.truth, briefing.core_intent, '回覆參考', ...briefing.suggested_replies.map(r => r.text)].join('\n\n');
    } else {
      result = await rewrite(config, input, get('style').value);
    }
    if (revision !== turn) return;
    get('title').textContent = explain ? '字面重點與可能解讀' : '改寫預覽';
    get('result').textContent = result;
    section.hidden = false;
    status.textContent = result === input ? '原句沒有改動，請自行確認。' : '';
  } catch {
    if (turn === revision) status.textContent = '未完成，請檢查內容與引擎設定。';
  } finally {
    buttons.forEach(btn => btn.disabled = false);
  }
};
get('copy').onclick = async () => {
  try {
    await navigator.clipboard.writeText(get('result').textContent);
    status.textContent = '已複製。';
  } catch {
    status.textContent = '請選取文字手動複製。';
  }
};

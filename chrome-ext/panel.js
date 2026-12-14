import { decode, peaceScore, popcorn, scoreLabel } from '../web-local/src/core/peace';
import { languages, locale, roast, setLocale, t } from '../web-local/src/core/i18n';
import { rewrite, getStyles } from '../web-local/src/core/relay';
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
const language = get('language');
function showPrivacy() {
  get('privacy').textContent = t(provider.value === 'demo' ? 'panelPrivacy' : 'panelCloud');
}
function translate() {
  document.documentElement.lang = language.value = locale;
  language.setAttribute('aria-label', t('language'));
  document.querySelectorAll('[data-i18n]').forEach(el => el.textContent = t(el.dataset.i18n));
  const style = get('style');
  const mode = get('mode');
  const selected = [style.value, mode.value];
  style.replaceChildren();
  mode.replaceChildren(new Option(t('detect'), 'auto'));
  for (const [key, item] of Object.entries(getStyles())) style.add(new Option(item.name, key));
  for (const key of modes) mode.add(new Option(getSkill(key).title, key));
  if (selected[0]) style.value = selected[0];
  mode.value = selected[1] || 'auto';
  showPrivacy();
}
language.onchange = () => {
  setLocale(language.value);
  clearResult();
  translate();
};
translate();

chrome.windows.getCurrent().then(async win => {
  const key = 'selection-' + win.id;
  function consume(record) {
    if (!record) return;
    chrome.storage.session.remove(key);
    if (Date.now() - record.time > 30000) return;
    clearResult();
    source.value = record.text;
    if (!record.text) status.textContent = t('maxLength');
  }
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === 'session') consume(changes[key]?.newValue);
  });
  consume((await chrome.storage.session.get(key))[key]);
});
provider.onchange = () => {
  get('key').value = '';
  get('credentials').hidden = provider.value === 'demo';
  showPrivacy();
};
get('form').oninput = clearResult;
get('form').onsubmit = async event => {
  event.preventDefault();
  const input = source.value.trim();
  if (!input) return;
  clearResult();
  const action = event.submitter?.value;
  if (Object.hasOwn(languages, action)) {
    get('title').textContent = t('localAside');
    get('result').lang = action;
    get('result').textContent = roast(input, action);
    section.hidden = false;
    return;
  }
  get('result').removeAttribute('lang');
  if (['office', 'culture', 'popcorn', 'peaceTitle'].includes(action)) {
    get('title').textContent = t(action);
    let text;
    if (action === 'peaceTitle') {
      const score = peaceScore(input);
      text = score === null ? t('peaceSpace') : score + '/100 · ' + scoreLabel(score) + t('entertainment');
    } else if (action === 'popcorn') {
      const lines = input.split(/[|｜\n]/).map(line => line.trim());
      text = lines.length === 2 && lines.every(Boolean) ? popcorn(...lines) : t('popcornFormat');
    } else {
      text = decode(action, input).map(item => item.title + '\n' + item.body).join('\n\n');
      if (action === 'culture') text += '\n\n' + t('lensDisclaimer');
    }
    get('result').textContent = text;
    section.hidden = false;
    return;
  }
  const turn = revision;
  const config = {
    provider: provider.value, geminiApiKey: get('key').value, groqApiKey: get('key').value,
    geminiModel: GEMINI_MODELS[0].id, groqModel: GROQ_MODELS[0].id,
  };
  status.textContent = t('working');
  const buttons = document.querySelectorAll('button, #language');
  buttons.forEach(btn => btn.disabled = true);
  try {
    const explain = action === 'explain';
    let result;
    if (explain) {
      const {briefing} = await analyzeConversation(input, new SlidingWindowMemory(5, null), get('mode').value, config);
      result = [briefing.truth, briefing.core_intent, t('replyTitle'), ...briefing.suggested_replies.map(r => r.text)].join('\n\n');
    } else {
      result = await rewrite(config, input, get('style').value);
    }
    if (revision !== turn) return;
    get('title').textContent = explain ? t('explanation') : t('previewTitle');
    get('result').textContent = result;
    section.hidden = false;
    status.textContent = result === input ? t('noChange') : '';
  } catch {
    if (turn === revision) status.textContent = t('panelError');
  } finally {
    buttons.forEach(btn => btn.disabled = false);
  }
};
get('copy').onclick = async () => {
  try {
    await navigator.clipboard.writeText(get('result').textContent);
    status.textContent = t('copyOk');
  } catch {
    status.textContent = t('copyFailed');
  }
};

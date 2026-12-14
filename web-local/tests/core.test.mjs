import { after, test } from 'node:test';
import assert from 'node:assert/strict';
import { createServer } from 'vite';

const vite = await createServer({
  server: { middlewareMode: true, hmr: false, watch: null },
  optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom',
});
after(() => vite.close());
const load = name => vite.ssrLoadModule('/src/core/' + name + '.ts');
const { getScenarios, offlineRewrite, getStyles } = await load('relay');
const scenarios = getScenarios();
const styles = getStyles();
const { SlidingWindowMemory } = await load('memory');
const { analyzeConversation } = await load('engine');
const { modes, getSchemaJsonText, buildRouterSystemPrompt } = await load('skills');
const { parseRouterResult } = await load('parser');

test('shared examples render as two-way conversations', () => {
  assert.ok(scenarios.length >= 1);
  const seen = new Set();
  for (const scenario of scenarios) {
    assert.ok(scenario.title.trim());
    assert.equal(scenario.lines.length, 2);
    for (const { raw, neutral } of scenario.lines) {
      assert.ok(raw.trim() && neutral.trim() && raw.length <= 1500 && neutral.length <= 1500);
      assert.ok(!seen.has(raw), 'duplicate source text');
      seen.add(raw);
      assert.equal(offlineRewrite(raw, 'neutral'), neutral);
    }
  }
  for (const style of Object.keys(styles)) {
    assert.match(offlineRewrite('我不同意，明天 15:00 不會到場！', style), /我不同意，明天 15:00 不會到場/);
  }
});

test('memory windows exclude latest before slicing and presets stay in memory', () => {
  const map = new Map();
  globalThis.localStorage = {getItem: k => map.get(k), setItem: (k, v) => map.set(k,v)};
  const original = new SlidingWindowMemory(5, 'first');
  for (let i = 1; i <= 5; i++) original.addTurn('me', 'previous ' + i);
  const last = original.addTurn('other', 'final');
  assert.equal(original.formatContextPrompt('final', last.id).windowTurnsUsed, 5);
  const sample = new SlidingWindowMemory(5, null);
  sample.replaceAll([{speaker:'me', text:'test'}]);
  assert.equal(new SlidingWindowMemory(5, 'first').getTotalCount(), 6);
  assert.equal(new SlidingWindowMemory(5, 'other').getTotalCount(), 0);
  assert.equal(map.size, 1);
});

test('a stated boundary takes precedence over dating recommendations', async () => {
  const result = await analyzeConversation('我不想再見面了，請不要再約我。', new SlidingWindowMemory(5, null), 'dating', {provider:'demo'});
  assert.match(result.briefing.truth, /尊重/);
  assert.ok(result.briefing.suggested_replies.every(x => !x.text.includes('約')));
});

test('registered scenarios are available to the router, parser and structured output', () => {
  assert.deepEqual(JSON.parse(getSchemaJsonText()).properties.detected_mode.enum, modes);
  for (const mode of modes) {
    assert.ok(buildRouterSystemPrompt().includes(mode));
    assert.equal(parseRouterResult(JSON.stringify({mode})).mode, mode);
  }
  assert.ok(!modes.includes('router'));
  assert.equal(parseRouterResult('{"mode":"unknown"}').mode, 'workplace');
});

const i18n = await load('i18n');
const { setLocale, resolveLocale, roast } = i18n;

test('US scenarios, localized skills and rewrites follow independent language choices', () => {
  assert.equal(resolveLocale('en_GB'), 'en-US');
  assert.equal(resolveLocale('zh-Hant'), 'zh-TW');
  assert.equal(resolveLocale('fr'), undefined);
  setLocale('en-US');
  try {
    assert.deepEqual(Object.keys(getStyles()), Object.keys(styles));
    for (const {lines} of getScenarios()) {
      for (const {raw, neutral} of lines) assert.equal(offlineRewrite(raw, 'neutral'), neutral);
    }
    assert.equal(offlineRewrite('你到底有沒有在看訊息？', 'neutral'), '請確認是否收到訊息。');
    assert.doesNotMatch(buildRouterSystemPrompt() + getSchemaJsonText(), /\p{Script=Han}/u);
  } finally {
    setLocale('zh-TW');
  }
  for (const key of Object.keys(styles)) {
    const result = offlineRewrite('Seriously, I won’t work Friday at 3 PM!!', key);
    assert.match(result, /I won’t work Friday at 3 PM\./);
    assert.doesNotMatch(result, /\p{Script=Han}/u);
  }
});

test('one line gets two local punchlines, but neither voice jokes about a refusal', () => {
  for (const line of ['最後一場', 'One last game']) {
    assert.match(roast(line, 'zh-TW'), /早餐店/);
    assert.match(roast(line, 'en-US'), /sixth season/);
  }
  assert.match(roast('改天約', 'en-US'), /Someday/);
  for (const line of ['No, thanks. One more game?', 'Don’t text me about dinner.', '不要再聯絡我，最後一場。']) {
    assert.match(roast(line, 'en-US'), /boundary/);
    assert.match(roast(line, 'zh-TW'), /界線/);
  }
});

test('English readings cover both source languages and keep private data local on refusal', async () => {
  setLocale('en-US');
  try {
    const analyze = (text, provider = 'demo') =>
      analyzeConversation(text, new SlidingWindowMemory(5, null), 'auto', { provider });
    const {briefing, router} = await analyze('QUICK FAVOR. Can you check this deck?');
    assert.equal(router.mode, 'workplace');
    assert.match(briefing.core_intent, /scope/);
    assert.match((await analyze('你要一起嗎')).briefing.truth, /invited/);
    const blocked = await analyze('Please stop texting me about dinner.', 'groq');
    assert.equal(blocked.provider, 'demo');
    assert.match(blocked.briefing.truth, /boundary/);
  } finally {
    setLocale('zh-TW');
  }
});


const { decode, examples, peaceScore, peacePair, dailyCount, recordConfirmed, popcorn } = await load('peace');

test('both decoders recognize every localized example, with a conservative fallback', () => {
  try {
    for (const mode of ['office', 'culture']) {
      for (const lang of ['en-US', 'zh-TW']) {
        setLocale(lang);
        const samples = examples(mode);
        for (const voice of ['en-US', 'zh-TW']) {
          setLocale(voice);
          for (const text of samples) {
            const reading = decode(mode, text);
            assert.equal(reading[0].title, i18n.t(mode + 'First'));
            assert.equal(reading[2].title, i18n.t('lensReply'));
          }
        }
      }
    }
    assert.equal(decode('culture', '今天天氣晴')[0].title, i18n.t('lensUnknown'));
    assert.match(decode('office', '你再想想')[2].body, /細節/);
    assert.match(decode('culture', '改天約')[1].body, /coffee/);
    assert.equal(decode('office', 'Leave me alone. Quick favor?').length, 1);
  } finally {
    setLocale('zh-TW');
  }
});

test('the gallery needs both sides and respects either speaker’s boundary', () => {
  assert.match(popcorn('五家都不要？', '五家都是拉麵！'), /菜單/);
  assert.match(popcorn('五家都是拉麵！', '五家都不要？', 'en-US'), /cuisines/);
  assert.match(popcorn('last game', 'playing', 'en-US'), /matches/);
  assert.match(popcorn('', '最後一場'), /等兩邊/);
  assert.match(popcorn('不要再聯絡我！', '最後一場'), /界線/);
  assert.match(popcorn('one last game', 'Please stop contacting me', 'en-US'), /boundary/);
});

test('scores exclude boundaries and confirmed improvements count only on the Taipei calendar day', () => {
  const raw = 'Seriously, why the hell are we meeting?!';
  const final = 'Why are we meeting?';
  assert.deepEqual(peacePair(raw, final), {before: 8, after: 100});
  assert.equal(peaceScore('你到底有沒有在看訊息？'), 76);
  assert.equal(peaceScore('Leave me alone!!'), null);
  assert.equal(peacePair('不要再打給我！！', final), null);
  const before = new Date('2026-12-14T15:59:59Z');
  const after = new Date('2026-12-14T16:00:00Z');
  const map = new Map();
  const previous = globalThis.localStorage;
  globalThis.localStorage = {getItem: k => map.get(k), setItem: (k, v) => map.set(k, v)};
  try {
    assert.equal(recordConfirmed(raw, raw, before), false);
    assert.equal(recordConfirmed(raw, 'I need space.', before), false);
    assert.equal(dailyCount(before), 0);
    assert.equal(recordConfirmed(raw, final, before), true);
    assert.equal(dailyCount(before), 1);
    assert.deepEqual(Object.keys(JSON.parse(map.values().next().value)), ['day', 'count']);
    assert.equal(dailyCount(after), 0);
    assert.equal(recordConfirmed(raw, final, after), true);
    assert.equal(dailyCount(after), 1);
  } finally {
    globalThis.localStorage = previous;
  }
});

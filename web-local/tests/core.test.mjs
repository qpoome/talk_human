import { after, test } from 'node:test';
import assert from 'node:assert/strict';
import { createServer } from 'vite';

const vite = await createServer({
  server: { middlewareMode: true, hmr: false, watch: null },
  optimizeDeps: { noDiscovery: true, include: [] }, appType: 'custom',
});
after(() => vite.close());
const load = name => vite.ssrLoadModule('/src/core/' + name + '.ts');
const { scenarios, offlineRewrite, styles } = await load('relay');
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

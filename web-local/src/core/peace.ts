import rules from '@shared/peace.json';
import demo from '@shared/demo.json';
import { locale, t } from './i18n';

export type Lens = 'office' | 'culture';
const boundary = new RegExp(demo.boundary, 'i');
const cues = rules.rules.map(rule => ({ test: new RegExp(rule.pattern, 'i'), cost: rule.cost }));

// This measures wording only. A clear boundary never needs to be softened for points.
export function peaceScore(text: string): number | null {
  if (!text.trim() || boundary.test(text)) return null;
  let value = 100;
  for (const cue of cues) if (cue.test.test(text)) value -= cue.cost;
  return Math.max(0, value);
}

export function peacePair(raw: string, final: string) {
  const before = peaceScore(raw);
  const after = peaceScore(final);
  return before === null || after === null ? null : {before, after};
}

export function scoreLabel(value: number) {
  return t(value >= 80 ? 'peaceCalm' : value >= 50 ? 'peaceWarm' : 'peaceHot');
}

export function popcorn(left: string, right: string, voice = locale): string {
  if (boundary.test(left) || boundary.test(right)) return rules.boundary[voice];
  if (!left.trim() || !right.trim()) return rules.waiting[voice];
  for (const rule of rules.spectator) {
    const a = new RegExp(rule.a, 'i');
    const b = new RegExp(rule.b, 'i');
    if ((a.test(left) && b.test(right)) || (a.test(right) && b.test(left))) return rule[voice];
  }
  return rules.fallback[voice];
}

export function examples(mode: Lens) {
  return rules[mode].map(entry => entry[locale].example);
}

export function decode(mode: Lens, text: string): {title: string; body: string}[] {
  if (!text.trim()) return [];
  if (boundary.test(text)) return [{title: t('peaceSpace'), body: rules.boundary[locale]}];
  const match = rules[mode].find(item => new RegExp(item.pattern, 'i').test(text));
  const result = (match ?? rules.unknown)[locale];
  return [
    {title: t(!match ? 'lensUnknown' : mode === 'office' ? 'officeFirst' : 'cultureFirst'), body: result.first},
    {title: t(!match ? 'lensCheck' : mode === 'office' ? 'officeSecond' : 'cultureSecond'), body: result.second},
    {title: t('lensReply'), body: result.reply},
  ];
}

const storageKey = 'talk-human:peace-today';
let memory = {day: '', count: 0};
const dateFormat = new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Asia/Taipei', year: 'numeric', month: '2-digit', day: '2-digit',
});

export function dailyCount(now = new Date()): number {
  const day = dateFormat.format(now);
  try {
    const stored = JSON.parse(localStorage.getItem(storageKey) ?? 'null');
    if (stored?.day === day && Number.isSafeInteger(stored.count) && stored.count >= 0) {
      memory = {day, count: Math.max(stored.count, memory.day === day ? memory.count : 0)};
    }
  } catch { /* Storage may be disabled. */ }
  if (memory.day !== day) memory = {day, count: 0};
  return memory.count;
}

export function recordConfirmed(raw: string, final: string, now = new Date()): boolean {
  const pair = peacePair(raw, final);
  if (!pair || pair.after <= pair.before) return false;
  dailyCount(now);
  memory.count++;
  try { localStorage.setItem(storageKey, JSON.stringify(memory)); } catch { /* Session only. */ }
  return true;
}

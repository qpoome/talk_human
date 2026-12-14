import us from '@shared/locales/en-US/relay.json';
import englishPrompt from '@shared/locales/en-US/tasks/relay.md?raw';
import { inputLocale, locale, t } from './i18n';
import rules from '@shared/relay.json';
import prompt from '@shared/tasks/relay.md?raw';
import type { EngineConfig } from '../types';
import { generateRewrite } from './engine';

interface Scenario {
  title: string;
  lines: {raw: string; neutral: string}[];
}

const files = import.meta.glob<Scenario>('../../../shared/examples/*.json', {eager: true, import: 'default'});
const englishFiles = import.meta.glob<Scenario>('../../../shared/locales/en-US/examples/*.json', {eager: true, import: 'default'});

export function getScenarios(lang = locale) {
  return Object.entries(lang === 'en-US' ? englishFiles : files).map(([path, data]) => ({
    ...data, id: path.split('/').pop()!.slice(0, -5),
  }));
}

interface Style {name: string; instruction: string; prefix?: string; suffix?: string}
export function getStyles(lang = locale): Record<string, Style> {
  return (lang === 'en-US' ? us : rules).styles;
}

const examples = new Map([...getScenarios('zh-TW'), ...getScenarios('en-US')]
  .flatMap(item => item.lines.map(line => [line.raw, line.neutral] as const)));

export function offlineRewrite(input: string, style: string): string {
  const lang = inputLocale(input);
  const tone = getStyles(lang)[style];
  let text = examples.get(input);
  if (!text && lang === 'en-US') {
    text = input;
    for (const [from, to] of us.replacements) text = text.replace(new RegExp(from, 'gi'), to);
    text = text.replace(/[?!]*\?[?!]*/g, '?').replace(/!+/g, '.').trim();
    if (text !== input) text = text.replace(/^[a-z]/, ch => ch.toUpperCase());
  }
  if (!text && lang === 'zh-TW') {
    text = input;
    for (const [from, to] of rules.replacements) text = text.replaceAll(from, to);
    text = text.replace(/[！!]+/g, '。').replace(/[?？]{2,}/g, '？').trim();
  }
  if (!text || !/[\p{L}\p{N}]/u.test(text)) throw new Error(t('emptyRewrite'));
  return (tone.prefix ?? '') + text + (tone.suffix ?? '');
}

export async function rewrite(config: EngineConfig, input: string, style: string): Promise<string> {
  if (!input.trim() || input.length > 1500) throw new Error(t('maxLength'));
  if (config.provider === 'demo') return offlineRewrite(input.trim(), style);
  const lang = inputLocale(input);
  const task = lang === 'en-US' ? englishPrompt + '\nTone: ' : prompt + '\n風格要求：';
  return generateRewrite(config, task + getStyles(lang)[style].instruction, input.trim());
}

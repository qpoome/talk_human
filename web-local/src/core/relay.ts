import rules from '@shared/relay.json';
import prompt from '@shared/tasks/relay.md?raw';
import type { EngineConfig } from '../types';
import { generateRewrite } from './engine';

interface Scenario {
  title: string;
  lines: {raw: string; neutral: string}[];
}

const files = import.meta.glob<Scenario>('../../../shared/examples/*.json', {eager: true, import: 'default'});
export const scenarios = Object.values(files);
export const styles: Record<string, {name: string; instruction: string; prefix?: string; suffix?: string}> = rules.styles;
const examples = new Map(scenarios.flatMap(item => item.lines.map(line => [line.raw, line.neutral] as const)));

export function offlineRewrite(input: string, style: string): string {
  let text = examples.get(input);
  if (!text) {
    text = input;
    for (const [from, to] of rules.replacements) text = text.replaceAll(from, to);
    text = text.replace(/[！!]+/g, '。').replace(/[?？]{2,}/g, '？').trim();
  }
  if (!/[\p{L}\p{N}]/u.test(text)) throw new Error('沒有可傳達的內容，請換個說法。');
  return (styles[style].prefix ?? '') + text + (styles[style].suffix ?? '');
}

export async function rewrite(config: EngineConfig, input: string, style: string): Promise<string> {
  if (!input.trim() || input.length > 1500) throw new Error('請輸入 1～1500 字。');
  if (config.provider === 'demo') return offlineRewrite(input.trim(), style);
  return generateRewrite(config, prompt + '\n風格要求：' + styles[style].instruction, input.trim());
}

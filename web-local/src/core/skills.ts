import { locale } from './i18n';
import englishTask from '@shared/locales/en-US/tasks/interpret.md?raw';
import interpretTask from '@shared/tasks/interpret.md?raw';
import outputSchema from '@shared/schema.json';
import type { ResolvedMode } from '../types';

export type SkillKey = 'router' | ResolvedMode;

export interface SkillDefinition {
  key: SkillKey;
  filename: string;
  title: string;
  content: string;
}

const files = import.meta.glob<string>('../../../shared/skills/*.md', {
  query: '?raw', eager: true, import: 'default',
});
const englishFiles = import.meta.glob<string>('../../../shared/locales/en-US/skills/*.md', {
  query: '?raw', eager: true, import: 'default',
});

function indexSkills(markdowns: Record<string, string>) {
  const definitions: Record<string, SkillDefinition> = Object.create(null);
  for (const [path, markdown] of Object.entries(markdowns)) {
    const key = path.split('/').pop()!.slice(0, -3);
    if (!/^[a-z][a-z0-9_-]{0,15}$/.test(key) || ['schema', 'auto', 'constructor'].includes(key)) {
      throw new Error('無效的規則檔名：' + key);
    }
    const content = markdown.trim();
    definitions[key] = {
      key, filename: path.slice(path.indexOf('shared/')),
      title: content.split('\n')[0].replace(/^#+\s*/, '').trim(), content,
    };
  }
  return definitions;
}
const defaults = indexSkills(files);
const english = indexSkills(englishFiles);
function definition(key: string) {
  return (locale === 'en-US' ? english[key] : undefined) ?? defaults[key];
}
export const modes = Object.keys(defaults).filter(key => key !== 'router');

const customOverrides: Partial<Record<SkillKey, string>> = {};

export function getSkill(key: SkillKey): SkillDefinition {
  const base = definition(key);
  return {
    ...base,
    content: customOverrides[locale + "/" + key] ?? base.content,
  };
}

export function getAllSkills(): SkillDefinition[] {
  return ['router', ...modes].map(getSkill);
}

export function setSkillOverride(key: SkillKey, markdown: string): void {
  const trimmed = markdown.trim();
  if (!trimmed || trimmed === definition(key).content) {
    delete customOverrides[locale + "/" + key];
  } else {
    customOverrides[locale + "/" + key] = trimmed;
  }
}

export function resetSkillOverride(key: SkillKey): void {
  delete customOverrides[locale + "/" + key];
}

export function isSkillModified(key: SkillKey): boolean {
  return typeof customOverrides[locale + "/" + key] === 'string';
}

export function getSchemaJsonText(): string {
  const properties = outputSchema.properties;
  return JSON.stringify({...outputSchema, properties: {
    ...properties, detected_mode: {...properties.detected_mode, enum: modes},
  }}, (k, v) => locale === 'en-US' && k === 'description' ? undefined : v, 2);
}

export function buildRouterSystemPrompt(): string {
  if (locale === 'en-US') return getSkill('router').content + '\nAvailable contexts: ' +
    modes.map(key => key + ' ' + getSkill(key).title).join(', ');
  return [
    getSkill('router').content,
    '所有可選情境：' + modes.map(key => key + ' ' + getSkill(key).title).join('、'),
    '',
    '## 強制輸出限制',
    '僅回傳合法 JSON，不得包含 Markdown 說明或任何額外文字。',
  ].join('\n');
}

export function buildAnalysisSystemPrompt(mode: ResolvedMode): string {
  const skill = getSkill(mode);
  return [
    skill.content,
    locale === 'en-US' ? englishTask : interpretTask,
    '',
    locale === 'en-US' ? 'Return only a JSON object matching this schema.' : '## 統一輸出 JSON Schema（必須嚴格遵守，僅回傳純 JSON 物件）',
    '```json',
    getSchemaJsonText(),
    '```',
  ].join('\n');
}

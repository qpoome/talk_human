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
const DEFAULT_SKILLS: Record<string, SkillDefinition> = Object.create(null);
for (const [path, markdown] of Object.entries(files)) {
  const key = path.split('/').pop()!.slice(0, -3);
  if (!/^[a-z][a-z0-9_-]{0,15}$/.test(key) || ['schema', 'auto', 'constructor'].includes(key)) {
    throw new Error('無效的規則檔名：' + key);
  }
  const content = markdown.trim();
  DEFAULT_SKILLS[key] = {
    key, filename: `shared/skills/${key}.md`,
    title: content.split('\n')[0].replace(/^#+\s*/, '').trim(), content,
  };
}
export const modes = Object.keys(DEFAULT_SKILLS).filter(key => key !== 'router');

const customOverrides: Partial<Record<SkillKey, string>> = {};

export function getSkill(key: SkillKey): SkillDefinition {
  const base = DEFAULT_SKILLS[key];
  return {
    ...base,
    content: customOverrides[key] ?? base.content,
  };
}

export function getAllSkills(): SkillDefinition[] {
  return ['router', ...modes].map(getSkill);
}

export function setSkillOverride(key: SkillKey, markdown: string): void {
  const trimmed = markdown.trim();
  if (!trimmed || trimmed === DEFAULT_SKILLS[key].content) {
    delete customOverrides[key];
  } else {
    customOverrides[key] = trimmed;
  }
}

export function resetSkillOverride(key: SkillKey): void {
  delete customOverrides[key];
}

export function isSkillModified(key: SkillKey): boolean {
  return typeof customOverrides[key] === 'string';
}

export function getSchemaJsonText(): string {
  const properties = outputSchema.properties;
  return JSON.stringify({...outputSchema, properties: {
    ...properties, detected_mode: {...properties.detected_mode, enum: modes},
  }}, null, 2);
}

export function buildRouterSystemPrompt(): string {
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
    interpretTask,
    '',
    '## 統一輸出 JSON Schema（必須嚴格遵守，僅回傳純 JSON 物件）',
    '```json',
    getSchemaJsonText(),
    '```',
  ].join('\n');
}

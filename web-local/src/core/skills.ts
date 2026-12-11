import routerSkillMd from '@shared/skills/router.md?raw';
import workplaceSkillMd from '@shared/skills/workplace.md?raw';
import datingSkillMd from '@shared/skills/dating.md?raw';
import outputSchema from '@shared/schema.json';
import type { ResolvedMode } from '../types';

export type SkillKey = 'router' | ResolvedMode;

export interface SkillDefinition {
  key: SkillKey;
  filename: string;
  title: string;
  content: string;
}

const DEFAULT_SKILLS: Record<SkillKey, SkillDefinition> = {
  router: {
    key: 'router',
    filename: 'shared/skills/router.md',
    title: '自動情境路由 (Router)',
    content: routerSkillMd.trim(),
  },
  workplace: {
    key: 'workplace',
    filename: 'shared/skills/workplace.md',
    title: '職場去噪模式 (Workplace Denoise)',
    content: workplaceSkillMd.trim(),
  },
  dating: {
    key: 'dating',
    filename: 'shared/skills/dating.md',
    title: '直男救星模式 (Dating Subtext)',
    content: datingSkillMd.trim(),
  },
};

const customOverrides: Partial<Record<SkillKey, string>> = {};

export function getSkill(key: SkillKey): SkillDefinition {
  const base = DEFAULT_SKILLS[key];
  return {
    ...base,
    content: customOverrides[key] ?? base.content,
  };
}

export function getAllSkills(): SkillDefinition[] {
  return [getSkill('router'), getSkill('workplace'), getSkill('dating')];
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
  return JSON.stringify(outputSchema, null, 2);
}

export function buildRouterSystemPrompt(): string {
  return [
    getSkill('router').content,
    '',
    '## 強制輸出限制',
    '僅回傳合法 JSON，不得包含 Markdown 說明或任何額外文字。',
  ].join('\n');
}

export function buildAnalysisSystemPrompt(mode: ResolvedMode): string {
  const skill = getSkill(mode);
  return [
    skill.content,
    '',
    '## 統一輸出 JSON Schema（必須嚴格遵守，僅回傳純 JSON 物件）',
    '```json',
    getSchemaJsonText(),
    '```',
  ].join('\n');
}

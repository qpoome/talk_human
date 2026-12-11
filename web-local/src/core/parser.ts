import type {
  RadarItem,
  RadarLevel,
  ResolvedMode,
  RouterResult,
  SubtextBriefing,
  SuggestedReply,
} from '../types';

/**
 * Repairs common minor JSON glitches emitted by LLMs:
 * - Unescaped literal newlines/tabs/control chars inside JSON string literals
 * - Trailing commas before `}` or `]`
 */
function repairJsonText(input: string): string {
  let out = '';
  let inString = false;
  let escaped = false;

  for (let i = 0; i < input.length; i += 1) {
    const ch = input[i];
    if (inString) {
      if (escaped) {
        out += ch;
        escaped = false;
      } else if (ch === '\\') {
        out += ch;
        escaped = true;
      } else if (ch === '"') {
        out += ch;
        inString = false;
      } else if (ch === '\n') {
        out += '\\n';
      } else if (ch === '\r') {
        out += '\\r';
      } else if (ch === '\t') {
        out += '\\t';
      } else if (ch.charCodeAt(0) < 0x20) {
        out += ' ';
      } else {
        out += ch;
      }
    } else {
      if (ch === '"') {
        inString = true;
      }
      out += ch;
    }
  }

  return out.replace(/,\s*([}\]])/g, '$1');
}

function tryParseObject(text: string): Record<string, unknown> | null {
  for (const candidate of [text, repairJsonText(text)]) {
    try {
      const parsed = JSON.parse(candidate);
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        return parsed as Record<string, unknown>;
      }
    } catch {
      // Try next variant
    }
  }
  return null;
}

/**
 * Finds the first balanced `{ ... }` substring respecting JSON string literals.
 */
function extractFirstBalancedObject(text: string): string | null {
  const start = text.indexOf('{');
  if (start === -1) return null;

  let depth = 0;
  let inString = false;
  let escaped = false;

  for (let i = start; i < text.length; i += 1) {
    const ch = text[i];
    if (inString) {
      if (escaped) {
        escaped = false;
      } else if (ch === '\\') {
        escaped = true;
      } else if (ch === '"') {
        inString = false;
      }
    } else if (ch === '"') {
      inString = true;
    } else if (ch === '{') {
      depth += 1;
    } else if (ch === '}') {
      depth -= 1;
      if (depth === 0) {
        return text.slice(start, i + 1);
      }
    }
  }
  return null;
}

/**
 * Extracts a JSON object from LLM output, tolerating Markdown code fences,
 * <think> blocks, raw newlines inside strings, trailing commas, or stray prose.
 */
export function extractJsonObject(raw: string): Record<string, unknown> {
  // Strip BOM and <think>...</think> reasoning blocks emitted by Qwen3 / R1 style models
  const trimmed = raw
    .replace(/^\uFEFF/, '')
    .replace(/<think>[\s\S]*?<\/think>/gi, '')
    .trim();
  if (!trimmed) {
    throw new Error('模型回傳空內容，無法解析情報簡報。');
  }

  // 1. Direct parse (raw + repaired)
  const direct = tryParseObject(trimmed);
  if (direct) return direct;

  // 2. Strip ```json ... ``` code fence if present
  const fenceMatch = trimmed.match(/```(?:json)?\s*([\s\S]*?)```/i);
  if (fenceMatch?.[1]) {
    const fenced = tryParseObject(fenceMatch[1].trim());
    if (fenced) return fenced;
  }

  // 3. First balanced `{ ... }` object (handles trailing commentary with braces)
  const balanced = extractFirstBalancedObject(trimmed);
  if (balanced) {
    const parsed = tryParseObject(balanced);
    if (parsed) return parsed;
  }

  // 4. Outermost `{` to `}` fallback
  const start = trimmed.indexOf('{');
  const end = trimmed.lastIndexOf('}');
  if (start !== -1 && end > start) {
    const outermost = tryParseObject(trimmed.slice(start, end + 1));
    if (outermost) return outermost;
  }

  // Capture diagnostic detail (truncated vs syntax error)
  let detail = '';
  try {
    JSON.parse(repairJsonText(trimmed));
  } catch (err) {
    detail = err instanceof Error ? `（${err.message}）` : '';
  }
  const tail = trimmed.length > 160 ? ` … ${trimmed.slice(-80)}` : '';
  throw new Error(
    `無法從模型輸出解析合法 JSON${detail}，請重試一次。片段：${trimmed.slice(0, 100)}${tail}`
  );
}

function deriveLevel(score: number): RadarLevel {
  if (score >= 71) return 'high';
  if (score >= 36) return 'medium';
  return 'low';
}

function clampScore(value: unknown): number {
  const num = typeof value === 'number' ? value : Number(value);
  if (Number.isNaN(num)) return 50;
  return Math.max(0, Math.min(100, Math.round(num)));
}

export function parseRouterResult(raw: string): RouterResult {
  const obj = extractJsonObject(raw);
  const rawMode = String(obj.mode ?? '').toLowerCase().trim();
  const mode: ResolvedMode = rawMode === 'dating' ? 'dating' : 'workplace';
  const confidence = clampScore(obj.confidence ?? 75);
  const reason =
    typeof obj.reason === 'string' && obj.reason.trim()
      ? obj.reason.trim()
      : mode === 'dating'
        ? '對話帶有情感試探或曖昧互動訊號'
        : '對話涉及工作任務、責任或職場溝通脈絡';

  return { mode, confidence, reason };
}

export function parseBriefingResult(
  raw: string,
  fallbackMode: ResolvedMode
): SubtextBriefing {
  const obj = extractJsonObject(raw);

  const rawMode = String(obj.detected_mode ?? fallbackMode).toLowerCase().trim();
  const detected_mode: ResolvedMode =
    rawMode === 'dating' || rawMode === 'workplace' ? rawMode : fallbackMode;

  const truth =
    typeof obj.truth === 'string' && obj.truth.trim()
      ? obj.truth.trim()
      : '對方正在傳達隱含訴求，建議先冷靜確認核心事實。';

  const core_intent =
    typeof obj.core_intent === 'string' && obj.core_intent.trim()
      ? obj.core_intent.trim()
      : truth;

  const rawActions = Array.isArray(obj.action_items) ? obj.action_items : [];
  const action_items = rawActions
    .map((item) => String(item ?? '').trim())
    .filter(Boolean)
    .slice(0, 3);
  if (action_items.length === 0) {
    action_items.push('先針對核心事實做簡短確認，避免過度解讀或被情緒牽動。');
  }

  const rawRadar = Array.isArray(obj.radar) ? obj.radar : [];
  const radar: RadarItem[] = rawRadar
    .map((entry): RadarItem | null => {
      if (!entry || typeof entry !== 'object') return null;
      const rec = entry as Record<string, unknown>;
      const label = typeof rec.label === 'string' ? rec.label.trim() : '';
      if (!label) return null;
      const score = clampScore(rec.score);
      const rawLevel = String(rec.level ?? '').toLowerCase();
      const level: RadarLevel =
        rawLevel === 'low' || rawLevel === 'medium' || rawLevel === 'high'
          ? rawLevel
          : deriveLevel(score);
      const note =
        typeof rec.note === 'string' && rec.note.trim() ? rec.note.trim() : undefined;
      return { label, score, level, note };
    })
    .filter((item): item is RadarItem => item !== null)
    .slice(0, 4);

  if (radar.length === 0) {
    radar.push(
      detected_mode === 'workplace'
        ? { label: '情緒雜訊值', score: 60, level: 'medium' }
        : { label: '曖昧訊號值', score: 60, level: 'medium' }
    );
  }

  const rawReplies = Array.isArray(obj.suggested_replies) ? obj.suggested_replies : [];
  const suggested_replies: SuggestedReply[] = rawReplies
    .map((entry): SuggestedReply | null => {
      if (!entry || typeof entry !== 'object') return null;
      const rec = entry as Record<string, unknown>;
      const style =
        typeof rec.style === 'string' && rec.style.trim() ? rec.style.trim() : '推薦回覆';
      const text = typeof rec.text === 'string' ? rec.text.trim() : '';
      if (!text) return null;
      return { style, text };
    })
    .filter((item): item is SuggestedReply => item !== null)
    .slice(0, 3);

  if (suggested_replies.length === 0) {
    suggested_replies.push({
      style: '穩重確認版',
      text: '收到，我整理一下目前的重點，稍後確認細節後回覆你。',
    });
  }

  return {
    detected_mode,
    truth,
    core_intent,
    action_items,
    radar,
    suggested_replies,
  };
}

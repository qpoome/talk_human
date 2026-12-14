import en from '@shared/locales/en-US/demo.json';
import { locale, t } from './i18n';
import demo from '@shared/demo.json';
import type {
  AnalysisMode,
  AnalysisOutput,
  EngineConfig,
  ResolvedMode,
  RouterResult,
  SubtextBriefing,
} from '../types';
import type { SlidingWindowMemory } from './memory';
import { buildAnalysisSystemPrompt, buildRouterSystemPrompt, modes, getSkill } from './skills';
import { extractJsonObject, parseBriefingResult, parseRouterResult } from './parser';
import { getPresets } from '../data/presets';

export interface ProgressUpdate {
  stage: 'routing' | 'loading-model' | 'analyzing';
  message: string;
  progress?: number; // 0..1 when downloading WebLLM weights
}

function model(id: string, name: string, hint: Parameters<typeof t>[0], memory = '') {
  return {
    id,
    get label() { return name + ' (' + t(hint) + memory + ')'; },
  };
}

export const GEMINI_MODELS = [
  model('gemini-3.5-flash-lite', 'Gemini 3.5 Flash-Lite', 'modelFast'),
  model('gemini-3.6-flash', 'Gemini 3.6 Flash', 'modelBalanced'),
  model('gemini-4-hydrogen', 'Gemini 4 Hydrogen', 'modelNew'),
];

export const GROQ_MODELS = [
  model('llama-3.3-70b-versatile', 'Llama 3.3 70B Versatile', 'modelDefault'),
  model('qwen/qwen3-32b', 'Qwen3 32B', 'modelChinese'),
  model('llama-3.1-8b-instant', 'Llama 3.1 8B Instant', 'modelSpeed'),
];

export const WEBLLM_MODELS = [
  model('Qwen2.5-7B-Instruct-q4f16_1-MLC', 'Qwen2.5 7B Instruct', 'modelStable', ' · ~5.1 GB VRAM'),
  model('Qwen3.5-9B-q4f16_1-MLC', 'Qwen3.5 9B', 'modelStrong', ' · ~6.4 GB VRAM'),
  model('Qwen3-8B-q4f16_1-MLC', 'Qwen3 8B', 'modelEfficient', ' · ~5.7 GB VRAM'),
  model('Llama-3.1-8B-Instruct-q4f16_1-MLC', 'Llama 3.1 8B Instruct', 'modelMulti', ' · ~5.0 GB VRAM'),
  model('Qwen3.5-4B-q4f16_1-MLC', 'Qwen3.5 4B', 'modelSmall', ' · ~3.9 GB VRAM'),
];

// Cached WebLLM runtime so subsequent calls stay instant without re-loading weights
interface MLCEngineLike {
  unload?: () => Promise<void>;
  chat: {
    completions: {
      create: (req: {
        messages: Array<{ role: 'system' | 'user' | 'assistant'; content: string }>;
        temperature?: number;
        max_tokens?: number;
        extra_body?: { enable_thinking?: boolean };
      }) => Promise<{
        choices: Array<{ message?: { content?: string | null } }>;
      }>;
    };
  };
}

let cachedWebLLMEngine: MLCEngineLike | null = null;
let cachedWebLLMModelId: string | null = null;

const TRANSIENT_HTTP_STATUSES = new Set([429, 500, 502, 503, 504]);

type GeminiSchemaKind = 'router' | 'briefing' | 'relay';
const GEMINI_RELAY_SCHEMA = {
  type: 'OBJECT', properties: { text: { type: 'STRING' } }, required: ['text'],
};

const GEMINI_ROUTER_SCHEMA = {
  type: 'OBJECT',
  properties: {
    mode: { type: 'STRING', enum: modes },
    confidence: { type: 'INTEGER' },
    reason: { type: 'STRING' },
  },
  required: ['mode', 'confidence', 'reason'],
};

const GEMINI_BRIEFING_SCHEMA = {
  type: 'OBJECT',
  properties: {
    detected_mode: { type: 'STRING', enum: modes },
    truth: { type: 'STRING' },
    core_intent: { type: 'STRING' },
    action_items: {
      type: 'ARRAY',
      items: { type: 'STRING' },
    },
    radar: {
      type: 'ARRAY',
      items: {
        type: 'OBJECT',
        properties: {
          label: { type: 'STRING' },
          score: { type: 'INTEGER' },
          level: { type: 'STRING', enum: ['low', 'medium', 'high'] },
          note: { type: 'STRING' },
        },
        required: ['label', 'score', 'level'],
      },
    },
    suggested_replies: {
      type: 'ARRAY',
      items: {
        type: 'OBJECT',
        properties: {
          style: { type: 'STRING' },
          text: { type: 'STRING' },
        },
        required: ['style', 'text'],
      },
    },
  },
  required: [
    'detected_mode',
    'truth',
    'core_intent',
    'action_items',
    'radar',
    'suggested_replies',
  ],
};

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function callGemini(
  apiKey: string,
  model: string,
  systemPrompt: string,
  userPrompt: string,
  schemaKind: GeminiSchemaKind,
  onProgress?: (update: ProgressUpdate) => void
): Promise<{ text: string; usedModel: string }> {
  if (!apiKey.trim()) {
    throw new Error(t('missingKey', {provider: 'Gemini'}));
  }

  const candidateModels = [
    model,
    ...GEMINI_MODELS.map((m) => m.id).filter((id) => id !== model),
  ];

  let lastStatus = 0;
  let lastErrSnippet = '';

  for (let mIdx = 0; mIdx < candidateModels.length; mIdx += 1) {
    const currentModel = candidateModels[mIdx];
    const maxAttempts = mIdx === 0 ? 2 : 1;

    for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
      if (mIdx > 0 && attempt === 1) {
        onProgress?.({
          stage: 'analyzing',
          message: t('switchModel', {code: lastStatus, model: currentModel}),
        });
      }

      const endpoint = `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(currentModel)}:generateContent`;
      const response = await fetch(endpoint, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'x-goog-api-key': apiKey.trim(),
        },
        body: JSON.stringify({
          system_instruction: {
            parts: [{ text: systemPrompt }],
          },
          contents: [
            {
              role: 'user',
              parts: [{ text: userPrompt }],
            },
          ],
          generationConfig: {
            temperature: 0.4,
            maxOutputTokens: 8192,
            responseMimeType: 'application/json',
            responseSchema:
              schemaKind === 'relay' ? GEMINI_RELAY_SCHEMA : schemaKind === 'router' ? GEMINI_ROUTER_SCHEMA : GEMINI_BRIEFING_SCHEMA,
          },
        }),
      });

      if (response.ok) {
        const data = (await response.json()) as {
          candidates?: Array<{
            finishReason?: string;
            content?: { parts?: Array<{ text?: string; thought?: boolean }> };
          }>;
        };
        const candidate = data.candidates?.[0];
        const parts = candidate?.content?.parts ?? [];
        // Exclude thinking parts emitted by Gemini 3.x / 4 thinking models
        const nonThoughtText = parts
          .filter((p) => !p.thought && typeof p.text === 'string')
          .map((p) => p.text ?? '')
          .join('')
          .trim();
        const fallbackText = parts
          .map((p) => p.text ?? '')
          .join('')
          .trim();
        const text = nonThoughtText || fallbackText;
        if (!text) {
          throw new Error(t('noOutput', {provider: 'Gemini'}));
        }
        return { text, usedModel: currentModel };
      }

      const errText = await response.text().catch(() => '');
      lastStatus = response.status;
      lastErrSnippet = errText.slice(0, 220);

      const isTransient = TRANSIENT_HTTP_STATUSES.has(response.status);
      const isModelUnavailable = response.status === 404;

      if (isTransient && attempt < maxAttempts) {
        onProgress?.({
          stage: 'analyzing',
          message: t('retry', {model: currentModel, code: response.status}),
        });
        await sleep(1200);
        continue;
      }

      if (isTransient || isModelUnavailable) {
        // Move on to next fallback Gemini model
        break;
      }

      // Auth / bad request errors (400, 401, 403): fail fast
      throw new Error(t('apiError', {provider: 'Gemini', code: response.status}) + ' ' + lastErrSnippet);
    }
  }

  if (lastStatus === 503 || lastStatus === 429) {
    throw new Error(
      t('busy', {code: lastStatus})
    );
  }
  throw new Error(t('apiError', {provider: 'Gemini', code: lastStatus}) + ' ' + lastErrSnippet);
}

async function callGroq(
  apiKey: string,
  model: string,
  systemPrompt: string,
  userPrompt: string
): Promise<string> {
  if (!apiKey.trim()) {
    throw new Error(t('missingKey', {provider: 'Groq'}));
  }

  const response = await fetch('https://api.groq.com/openai/v1/chat/completions', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${apiKey.trim()}`,
    },
    body: JSON.stringify({
      model,
      temperature: 0.4,
      response_format: { type: 'json_object' },
      messages: [
        { role: 'system', content: systemPrompt },
        { role: 'user', content: userPrompt },
      ],
    }),
  });

  if (!response.ok) {
    const errText = await response.text().catch(() => '');
    throw new Error(t('apiError', {provider: 'Groq', code: response.status}) + ' ' + errText.slice(0, 220));
  }

  const data = (await response.json()) as {
    choices?: Array<{ message?: { content?: string } }>;
  };
  const text = data.choices?.[0]?.message?.content;
  if (!text) {
    throw new Error(t('noOutput', {provider: 'Groq'}));
  }
  return text;
}

async function ensureWebLLMEngine(
  modelId: string,
  onProgress?: (update: ProgressUpdate) => void
): Promise<MLCEngineLike> {
  if (import.meta.env.MODE === 'extension') throw new Error(t('noWebllm'));
  if (!('gpu' in navigator)) {
    throw new Error(
      t('noGpu')
    );
  }

  if (cachedWebLLMEngine && cachedWebLLMModelId === modelId) {
    return cachedWebLLMEngine;
  }

  // Release previous model weights from GPU VRAM before loading another 7B/9B model
  if (cachedWebLLMEngine?.unload) {
    try {
      await cachedWebLLMEngine.unload();
    } catch {
      // Ignore cleanup errors and proceed with new engine
    }
    cachedWebLLMEngine = null;
    cachedWebLLMModelId = null;
  }

  onProgress?.({
    stage: 'loading-model',
    message: t('init', {model: modelId}),
    progress: 0,
  });

  const webllm = await import('@mlc-ai/web-llm');
  const engine = await webllm.CreateMLCEngine(modelId, {
    initProgressCallback: (report) => {
      onProgress?.({
        stage: 'loading-model',
        message: report.text || t('loading', {model: modelId}),
        progress: typeof report.progress === 'number' ? report.progress : undefined,
      });
    },
  });

  cachedWebLLMEngine = engine as unknown as MLCEngineLike;
  cachedWebLLMModelId = modelId;
  return cachedWebLLMEngine;
}

async function callWebLLM(
  modelId: string,
  systemPrompt: string,
  userPrompt: string,
  onProgress?: (update: ProgressUpdate) => void
): Promise<string> {
  const engine = await ensureWebLLMEngine(modelId, onProgress);
  const isQwen3Family = modelId.startsWith('Qwen3');
  const completion = await engine.chat.completions.create({
    temperature: 0.35,
    max_tokens: 1500,
    ...(isQwen3Family ? { extra_body: { enable_thinking: false } } : {}),
    messages: [
      { role: 'system', content: systemPrompt },
      { role: 'user', content: userPrompt },
    ],
  });

  const text = completion.choices[0]?.message?.content;
  if (!text) {
    throw new Error(t('noOutput', {provider: 'WebLLM'}));
  }
  return text;
}

function contains(text: string, word: string) {
  return /^[a-z ]+$/i.test(word) ? new RegExp('\\b' + word + '\\b', 'i').test(text) : text.includes(word);
}

function heuristicRoute(latest: string, context: string): RouterResult {
  for (const text of [latest, context]) {
    const [mode, hits] = Object.entries(demo.keywords)
      .filter(([key]) => modes.includes(key))
      .map(([key, words]) => [key, words.filter(word => contains(text, word)).length] as const)
      .sort((a,b) => b[1] - a[1])[0];
    if (hits) return {
      mode, confidence: Math.min(90, 45 + hits * 10),
      reason: t('match', {name: getSkill(mode).title}),
    };
  }
  return {mode: 'general', confidence: 0, reason: t('noClues')};
}

function buildFallbackDemoBriefing(
  message: string,
  mode: ResolvedMode
): SubtextBriefing {
  const pack = locale === 'en-US' ? en : demo;
  const example = new RegExp(demo.boundary, 'i').test(message) ? pack.refusal : pack.uncertain;
  const cue = demo.cases.find(item => new RegExp(item.pattern, 'i').test(message));
  const match = pack.cases.find(item => item.id === cue?.id);
  if (match && example !== pack.refusal) {
    return {
      detected_mode: mode, ...example, truth: match.truth, core_intent: match.intent,
      action_items: [t('optional')],
      suggested_replies: [{style: t('clarify'), text: match.reply}, example.suggested_replies[0]],
    } as SubtextBriefing;
  }
  if (example === pack.refusal || mode !== 'workplace' || !demo.keywords.workplace.some(w => contains(message, w))) {
    return {detected_mode: mode, ...example} as SubtextBriefing;
  }

  if (locale === 'en-US') return {detected_mode: mode, ...en.workplace} as SubtextBriefing;

  const looksUrgent = /急|明天|馬上|盡快|老闆|意外/.test(message);
  return {
    detected_mode: 'workplace',
    truth: '訊息涉及工作事項，請以原文的要求和時間為準。',
    core_intent:
      '可以確認具體需求和期限，目前無法判定責任歸屬。',
    action_items: [
      '確認實際交付物與明確截止時間，避免口頭模糊承諾。',
      '用中性書面訊息對齊範圍，必要時請對方排序優先級。',
    ],
    radar: [
      {
        label: '情緒雜訊值',
        score: looksUrgent ? 76 : 54,
        level: looksUrgent ? 'high' : 'medium',
        note: 'Demo 離線試玩估算',
      },
      {
        label: '甩鍋指數',
        score: 68,
        level: 'medium',
        note: '規格邊界仍需書面對齊',
      },
      {
        label: '真實急迫度',
        score: looksUrgent ? 72 : 40,
        level: looksUrgent ? 'high' : 'medium',
        note: looksUrgent ? '提及明確時間壓力' : '可依既定排程處理',
      },
    ],
    suggested_replies: [
      {
        style: '專業對齊版',
        text: '收到！為了確保交付符合預期，方便先確認一下這次最核心的兩個目標與預計截止時間嗎？確認後我馬上排入處理。',
      },
      {
        style: '佛系保命版',
        text: '了解，謝謝提醒！我這邊先盤點一下手邊資料，等等整理出具體進度再同步給您確認。',
      },
      {
        style: '溫和設界線版',
        text: '明白這項任務很重要。目前我手邊還有原定進度在跑，若這件需要優先處理，方便確認一下要調整哪一項的時程嗎？',
      },
    ],
  };
}

async function runProviderCall(
  config: EngineConfig,
  systemPrompt: string,
  userPrompt: string,
  schemaKind: GeminiSchemaKind,
  onProgress?: (update: ProgressUpdate) => void
): Promise<{ text: string; usedModel?: string }> {
  switch (config.provider) {
    case 'gemini':
      return callGemini(
        config.geminiApiKey,
        config.geminiModel,
        systemPrompt,
        userPrompt,
        schemaKind,
        onProgress
      );
    case 'groq':
      return { text: await callGroq(config.groqApiKey, config.groqModel, systemPrompt, userPrompt) };
    case 'webllm':
      return { text: await callWebLLM(config.webllmModel, systemPrompt, userPrompt, onProgress) };
    default:
      throw new Error(t('noCloud'));
  }
}

export async function generateRewrite(config: EngineConfig, prompt: string, message: string): Promise<string> {
  const result = await runProviderCall(config, prompt, JSON.stringify({message}), 'relay');
  const data = extractJsonObject(result.text);
  if (Object.keys(data).length !== 1 || typeof data.text !== 'string' || !data.text.trim() || data.text.length > 1800) {
    throw new Error(t('invalidRewrite'));
  }
  return data.text.trim();
}

export async function analyzeConversation(
  latestMessage: string,
  memory: SlidingWindowMemory,
  requestedMode: AnalysisMode,
  config: EngineConfig,
  excludeTurnId?: string,
  onProgress?: (update: ProgressUpdate) => void
): Promise<AnalysisOutput> {
  const startTime = performance.now();
  const { prompt: contextPrompt, windowTurnsUsed } = memory.formatContextPrompt(
    latestMessage,
    excludeTurnId
  );

  // Zero-key Demo Mock Engine
  const boundary = new RegExp(demo.boundary, 'i').test(latestMessage);
  if (boundary || config.provider === 'demo') {
    onProgress?.({
      stage: 'analyzing',
      message: t('runningDemo'),
    });
    await new Promise((r) => setTimeout(r, 420));

    const normalized = latestMessage.trim();
    const matchedPreset = getPresets().find(
      (p) => p.latestMessage.trim() === normalized
    );

    let routerResult: RouterResult | undefined;
    let resolvedMode: ResolvedMode;

    if (requestedMode === 'auto') {
      if (matchedPreset) {
        routerResult = {
          mode: matchedPreset.modeHint,
          confidence: 96,
          reason: matchedPreset.demoRouterReason,
        };
      } else {
        routerResult = heuristicRoute(normalized, contextPrompt);
      }
      resolvedMode = routerResult.mode;
    } else {
      resolvedMode = requestedMode;
    }

    const briefing: SubtextBriefing =
      !boundary && matchedPreset && matchedPreset.modeHint === resolvedMode
        ? matchedPreset.demoBriefing
        : buildFallbackDemoBriefing(normalized, resolvedMode);

    return {
      briefing,
      router: routerResult,
      provider: 'demo',
      modelLabel: boundary ? t('boundary') : t('demoEngine'),
      latencyMs: Math.round(performance.now() - startTime),
      windowTurnsUsed,
    };
  }

  // Real Hybrid Engine (Gemini Flash / Groq / WebLLM)
  let routerResult: RouterResult | undefined;
  let resolvedMode: ResolvedMode;

  if (requestedMode === 'auto') {
    onProgress?.({
      stage: 'routing',
      message: t('routing'),
    });
    const rawRouterRes = await runProviderCall(
      config,
      buildRouterSystemPrompt(),
      contextPrompt,
      'router',
      onProgress
    );
    routerResult = parseRouterResult(rawRouterRes.text);
    resolvedMode = routerResult.mode;
  } else {
    resolvedMode = requestedMode;
  }

  onProgress?.({
    stage: 'analyzing',
    message: t('reading') + ' · ' + getSkill(resolvedMode).title,
  });

  const rawBriefingRes = await runProviderCall(
    config,
    buildAnalysisSystemPrompt(resolvedMode),
    contextPrompt,
    'briefing',
    onProgress
  );
  const briefing = parseBriefingResult(rawBriefingRes.text, resolvedMode);

  const usedGeminiModel = rawBriefingRes.usedModel || config.geminiModel;
  const geminiLabel =
    usedGeminiModel !== config.geminiModel
      ? `Gemini · ${usedGeminiModel} (${t('backup')})`
      : `Gemini · ${usedGeminiModel}`;

  const modelLabel =
    config.provider === 'gemini'
      ? geminiLabel
      : config.provider === 'groq'
        ? `Groq · ${config.groqModel}`
        : `WebLLM · ${config.webllmModel}`;

  return {
    briefing,
    router: routerResult,
    provider: config.provider,
    modelLabel,
    latencyMs: Math.round(performance.now() - startTime),
    windowTurnsUsed,
  };
}

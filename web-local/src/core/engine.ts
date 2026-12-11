import type {
  AnalysisMode,
  AnalysisOutput,
  EngineConfig,
  ResolvedMode,
  RouterResult,
  SubtextBriefing,
} from '../types';
import type { SlidingWindowMemory } from './memory';
import { buildAnalysisSystemPrompt, buildRouterSystemPrompt } from './skills';
import { parseBriefingResult, parseRouterResult } from './parser';
import { PRESET_SCENARIOS } from '../data/presets';

export interface ProgressUpdate {
  stage: 'routing' | 'loading-model' | 'analyzing';
  message: string;
  progress?: number; // 0..1 when downloading WebLLM weights
}

export const GEMINI_MODELS = [
  { id: 'gemini-3.5-flash-lite', label: 'Gemini 3.5 Flash-Lite (推薦 · 極速)' },
  { id: 'gemini-3.6-flash', label: 'Gemini 3.6 Flash (均衡進階)' },
  { id: 'gemini-4-hydrogen', label: 'Gemini 4 Hydrogen (高效新世代)' },
];

export const GROQ_MODELS = [
  { id: 'llama-3.3-70b-versatile', label: 'Llama 3.3 70B Versatile (推薦)' },
  { id: 'qwen/qwen3-32b', label: 'Qwen3 32B (中文佳)' },
  { id: 'llama-3.1-8b-instant', label: 'Llama 3.1 8B Instant (極速)' },
];

export const WEBLLM_MODELS = [
  { id: 'Qwen2.5-7B-Instruct-q4f16_1-MLC', label: 'Qwen2.5 7B Instruct (推薦 · 繁中穩定 · ~5.1GB VRAM)' },
  { id: 'Qwen3.5-9B-q4f16_1-MLC', label: 'Qwen3.5 9B (最強中文理解 · ~6.4GB VRAM)' },
  { id: 'Qwen3-8B-q4f16_1-MLC', label: 'Qwen3 8B (高效中文 · ~5.7GB VRAM)' },
  { id: 'Llama-3.1-8B-Instruct-q4f16_1-MLC', label: 'Llama 3.1 8B Instruct (多語通用 · ~5.0GB VRAM)' },
  { id: 'Qwen3.5-4B-q4f16_1-MLC', label: 'Qwen3.5 4B (中階顯卡備選 · ~3.9GB VRAM)' },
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

type GeminiSchemaKind = 'router' | 'briefing';

const GEMINI_ROUTER_SCHEMA = {
  type: 'OBJECT',
  properties: {
    mode: { type: 'STRING', enum: ['workplace', 'dating'] },
    confidence: { type: 'INTEGER' },
    reason: { type: 'STRING' },
  },
  required: ['mode', 'confidence', 'reason'],
};

const GEMINI_BRIEFING_SCHEMA = {
  type: 'OBJECT',
  properties: {
    detected_mode: { type: 'STRING', enum: ['workplace', 'dating'] },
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
    throw new Error('請先在右側設定面板填入 Gemini API Key（Google AI Studio 可免費取得），或切換至 Demo / WebLLM 模式。');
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
          message: `原模型目前尖峰高負載 (${lastStatus})，自動切換備援模型 ${currentModel}…`,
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
              schemaKind === 'router' ? GEMINI_ROUTER_SCHEMA : GEMINI_BRIEFING_SCHEMA,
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
          throw new Error('Gemini API 未回傳內容，請檢查模型名稱或稍後再試。');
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
          message: `Gemini ${currentModel} 暫時高負載 (${response.status})，1.2 秒後自動重試…`,
        });
        await sleep(1200);
        continue;
      }

      if (isTransient || isModelUnavailable) {
        // Move on to next fallback Gemini model
        break;
      }

      // Auth / bad request errors (400, 401, 403): fail fast
      throw new Error(`Gemini API 呼叫失敗 (${response.status})：${lastErrSnippet}`);
    }
  }

  if (lastStatus === 503 || lastStatus === 429) {
    throw new Error(
      `Gemini 服務目前處於尖峰高負載（HTTP ${lastStatus}），已自動重試並嘗試所有備援模型仍暫時忙碌。請稍候 10～30 秒再試，或先切換至 Groq / WebLLM 模式。`
    );
  }
  throw new Error(`Gemini API 呼叫失敗 (${lastStatus})：${lastErrSnippet}`);
}

async function callGroq(
  apiKey: string,
  model: string,
  systemPrompt: string,
  userPrompt: string
): Promise<string> {
  if (!apiKey.trim()) {
    throw new Error('請先在右側設定面板填入 Groq API Key（console.groq.com 可免費申請），或切換至 Demo / WebLLM 模式。');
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
    throw new Error(`Groq API 呼叫失敗 (${response.status})：${errText.slice(0, 220)}`);
  }

  const data = (await response.json()) as {
    choices?: Array<{ message?: { content?: string } }>;
  };
  const text = data.choices?.[0]?.message?.content;
  if (!text) {
    throw new Error('Groq API 未回傳內容，請稍後再試。');
  }
  return text;
}

async function ensureWebLLMEngine(
  modelId: string,
  onProgress?: (update: ProgressUpdate) => void
): Promise<MLCEngineLike> {
  if (!('gpu' in navigator)) {
    throw new Error(
      '此瀏覽器不支援 WebGPU，無法執行本地 WebLLM。請使用最新版 Chrome / Edge，或改用 Gemini Flash / Groq 免費雲端引擎。'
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
    message: `正在初始化本地模型 ${modelId}（首次需下載並快取於瀏覽器）…`,
    progress: 0,
  });

  const webllm = await import('@mlc-ai/web-llm');
  const engine = await webllm.CreateMLCEngine(modelId, {
    initProgressCallback: (report) => {
      onProgress?.({
        stage: 'loading-model',
        message: report.text || `正在載入 ${modelId}…`,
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
    throw new Error('WebLLM 未回傳內容，請再試一次。');
  }
  return text;
}

function heuristicRoute(text: string): RouterResult {
  const datingKeywords = [
    '約會', '週末', '想你', '喜歡', '曖昧', '拉麵', '吃飯', '不用管我', '沒關係',
    '陪你', '電影', '對象', '早安', '晚安', '出門', '約嗎', '生氣', '哄',
  ];
  const workplaceKeywords = [
    '主管', '老闆', '客戶', '開會', '簡報', '專案', '報表', '進度', '加班',
    'KPI', '交付', '信件', '同事', 'PM', '急件', '預算', '需求', '上線',
  ];

  let datingHits = 0;
  let workplaceHits = 0;
  for (const kw of datingKeywords) {
    if (text.includes(kw)) datingHits += 1;
  }
  for (const kw of workplaceKeywords) {
    if (text.includes(kw)) workplaceHits += 1;
  }

  if (datingHits > workplaceHits) {
    return {
      mode: 'dating',
      confidence: Math.min(95, 72 + datingHits * 6),
      reason: '偵測到情感互動、邀約或關係試探語境（Demo 規則路由）',
    };
  }
  return {
    mode: 'workplace',
    confidence: Math.min(95, 74 + workplaceHits * 6),
    reason: '偵測到職場任務、協作或壓力溝通語境（Demo 規則路由）',
  };
}

function buildFallbackDemoBriefing(
  message: string,
  mode: ResolvedMode
): SubtextBriefing {
  if (mode === 'dating') {
    const looksDefensive = /不用|沒關係|隨便|都好|算了/.test(message);
    return {
      detected_mode: 'dating',
      truth: looksDefensive
        ? '表面說「沒關係／不用」，背後大概率帶著一點期待或小小在意，希望你主動確認。'
        : '對方願意開啟互動或拋出線索，正在觀察你的接球意願與溫度。',
      core_intent:
        '這則訊息重點不在字面結論，而在「你想不想延續對話並給出正向回饋」。建議接住情緒再輕鬆往下聊。',
      action_items: [
        '先正向回應對方提到的情緒或細節，不要只回「嗯嗯」「好喔」。',
        '保留輕鬆的對話鉤子，讓對方容易接話。',
      ],
      radar: [
        {
          label: '曖昧丟球率',
          score: looksDefensive ? 64 : 78,
          level: looksDefensive ? 'medium' : 'high',
          note: 'Demo 離線試玩估算',
        },
        {
          label: '反話／試探指數',
          score: looksDefensive ? 84 : 45,
          level: looksDefensive ? 'high' : 'medium',
          note: looksDefensive ? '含退讓型反話關鍵字' : '語氣偏向自然分享',
        },
        {
          label: '好感訊號強度',
          score: 74,
          level: 'high',
          note: '願意主動投入字數互動',
        },
      ],
      suggested_replies: [
        {
          style: '幽默接球版',
          text: '聽起來背後還有下半集故事喔？快跟我說說，我剛好很有空聽你講～',
        },
        {
          style: '直球升溫版',
          text: '我剛剛就在想你會不會提到這個！改天我們直接約出來邊吃邊聊吧？',
        },
        {
          style: '穩重留白版',
          text: '我有認真看你說的，感覺你最近也挺辛苦的。別給自己太大壓力，有想聊的時候隨時找我。',
        },
      ],
    };
  }

  const looksUrgent = /急|明天|馬上|盡快|老闆|意外/.test(message);
  return {
    detected_mode: 'workplace',
    truth: '扣除對方焦慮與修飾語氣後，核心只是希望你對齊下一步交付內容與時間點。',
    core_intent:
      '對方可能正承受上游壓力或缺乏明確細節，才會用語氣施壓；把模糊要求轉成具體條列就能快速降溫。',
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
      throw new Error('Demo 模式不呼叫外部推理引擎。');
  }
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
  if (config.provider === 'demo') {
    onProgress?.({
      stage: 'analyzing',
      message: 'Demo 模式：正在模擬動態 Skill 規則與滑動視窗分析…',
    });
    await new Promise((r) => setTimeout(r, 420));

    const normalized = latestMessage.trim();
    const matchedPreset = PRESET_SCENARIOS.find(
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
        routerResult = heuristicRoute(contextPrompt);
      }
      resolvedMode = routerResult.mode;
    } else {
      resolvedMode = requestedMode;
    }

    const briefing: SubtextBriefing =
      matchedPreset && matchedPreset.modeHint === resolvedMode
        ? matchedPreset.demoBriefing
        : buildFallbackDemoBriefing(normalized, resolvedMode);

    return {
      briefing,
      router: routerResult,
      provider: 'demo',
      modelLabel: 'Demo 模擬引擎（免 Key 試玩）',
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
      message: '正在透過 shared/skills/router.md 判斷對話情境…',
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
    message:
      resolvedMode === 'workplace'
        ? '已載入 workplace.md，正在過濾情緒雜訊並萃取任務…'
        : '已載入 dating.md，正在解碼潛台詞與好感訊號…',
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
      ? `Gemini · ${usedGeminiModel} (自動備援)`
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

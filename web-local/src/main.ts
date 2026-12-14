import './style.css';
import './relay.css';
import { icon, logo, mountRelay } from './ui/relay';
import type {
  AnalysisMode,
  AnalysisOutput,
  EngineConfig,
  EngineProvider,
  SpeakerRole,
} from './types';
import { SlidingWindowMemory } from './core/memory';
import {
  analyzeConversation,
  GEMINI_MODELS,
  GROQ_MODELS,
  WEBLLM_MODELS,
  type ProgressUpdate,
} from './core/engine';
import {
  getAllSkills,
  modes,
  getSchemaJsonText,
  getSkill,
  isSkillModified,
  resetSkillOverride,
  setSkillOverride,
  type SkillKey,
} from './core/skills';
import { PRESET_SCENARIOS } from './data/presets';
import { exportBriefingCardPng } from './ui/exportCard';
import { escapeHtml, renderBriefingCard, renderMemoryFeed } from './ui/render';

const CONFIG_STORAGE_KEY = 'talk-human:config:v1';

const DEFAULT_CONFIG: EngineConfig = {
  provider: 'demo',
  geminiApiKey: '',
  geminiModel: GEMINI_MODELS[0].id,
  groqApiKey: '',
  groqModel: GROQ_MODELS[0].id,
  webllmModel: WEBLLM_MODELS[0].id,
  windowSize: 8,
};

function loadConfig(): EngineConfig {
  try {
    const raw = localStorage.getItem(CONFIG_STORAGE_KEY);
    if (!raw) return { ...DEFAULT_CONFIG };
    const parsed = JSON.parse(raw) as Partial<EngineConfig>;
    const validGeminiIds = new Set(GEMINI_MODELS.map((m) => m.id));
    const validWebllmIds = new Set(WEBLLM_MODELS.map((m) => m.id));
    const geminiModel =
      parsed.geminiModel && validGeminiIds.has(parsed.geminiModel)
        ? parsed.geminiModel
        : DEFAULT_CONFIG.geminiModel;
    const webllmModel =
      parsed.webllmModel && validWebllmIds.has(parsed.webllmModel)
        ? parsed.webllmModel
        : DEFAULT_CONFIG.webllmModel;
    return {
      ...DEFAULT_CONFIG,
      ...parsed,
      geminiModel,
      webllmModel,
      windowSize: Math.max(5, Math.min(10, Number(parsed.windowSize ?? 8))),
    };
  } catch {
    return { ...DEFAULT_CONFIG };
  }
}

function saveConfig(config: EngineConfig): void {
  try {
    localStorage.setItem(CONFIG_STORAGE_KEY, JSON.stringify(config));
  } catch {
    // Ignore storage errors
  }
}

// Application State
const config = loadConfig();
let personalMemory = new SlidingWindowMemory(config.windowSize, 'talk-human:room:1');
let memory = personalMemory;
let currentMode: AnalysisMode = 'auto';
let composerSpeaker: SpeakerRole = 'other';
let activeOutput: AnalysisOutput | null = null;
let selectedTurnId: string | null = null;
let isRunning = false;
let activeDrawerTab: SkillKey | 'schema' = 'workplace';

// Restore latest saved analysis if any
const existingTurns = memory.getAllTurns();
for (let i = existingTurns.length - 1; i >= 0; i -= 1) {
  if (existingTurns[i].analysis) {
    activeOutput = existingTurns[i].analysis ?? null;
    selectedTurnId = existingTurns[i].id;
    break;
  }
}

const appRoot = document.querySelector<HTMLDivElement>('#app');
if (!appRoot) {
  throw new Error('找不到 #app 掛載節點');
}

function buildShellHtml(): string {
  const presetsHtml = PRESET_SCENARIOS.map(
    (preset) => `
      <button type="button" class="preset-chip" data-preset-id="${escapeHtml(preset.id)}">
        <span class="preset-dot ${preset.modeHint}"></span>
        <span>${escapeHtml(preset.title)}</span>
      </button>
    `
  ).join('');

  return `
    <div class="app-shell">
      <header class="topbar">
        <div class="brand">${logo}<h1>講人話</h1><span>talk human</span></div>
        <nav aria-label="功能">
          <button data-page="relay">${icon('swap')}和平傳聲筒</button>
          <button data-page="analysis">${icon('bubble')}潛台詞翻譯</button>
        </nav>
        <button type="button" id="settings-open">${icon('tune')}<span id="provider-name"></span></button>
      </header>

      <main id="relay"></main>
      <main id="analysis" hidden>
        <div class="topbar-controls">
          <label>情境
            <select id="mode">
              <option value="auto">自動判斷</option>
              ${modes.map(key => `<option value="${key}">${escapeHtml(getSkill(key).title)}</option>`).join('')}
            </select>
          </label>
          <label>私人對話
            <select id="thread">
              <option value="1">對話一</option>
              <option value="2">對話二</option>
              <option value="3">對話三</option>
              <option value="legacy">舊版紀錄</option>
            </select>
          </label>
          <button type="button" class="btn-ghost" id="btn-open-skills">📜 Skill 規則庫</button>
        </div>
      <div class="workspace-grid">
        <!-- Left Column: Short-term Memory + Input -->
        <section class="panel">
          <div class="panel-header">
            <h2 class="panel-title">
              <span>🧠 短期記憶上下文</span>
              <span class="pill neutral" id="memory-badge">0 / ${config.windowSize} 輪</span>
            </h2>
            <button type="button" class="btn-ghost btn-sm" id="btn-clear-memory">清空紀錄</button>
          </div>

          <div class="preset-section">
            <div class="preset-label">一鍵載入經典情境範例</div>
            <div class="preset-list" id="preset-list">${presetsHtml}</div>
          </div>

          <div class="memory-feed" id="memory-feed"></div>

          <form class="composer" id="composer-form">
            <div class="composer-top">
              <div class="segmented" role="group" aria-label="發言角色">
                <button type="button" class="segmented-btn active" data-speaker="other">收到對方訊息（分析）</button>
                <button type="button" class="segmented-btn" data-speaker="me">補充我方發言（僅存記憶）</button>
              </div>
            </div>
            <textarea
              id="message-input"
              class="composer-textarea"
              placeholder="貼上對方剛傳來的訊息…（Ctrl + Enter 送出）"
            ></textarea>
            <div class="composer-footer">
              <span class="composer-hint" id="composer-hint">分析時會自動帶入最近 ${config.windowSize} 輪對話，避免單句斷章取義</span>
              <button type="submit" class="btn-primary" id="btn-submit">透視潛台詞</button>
            </div>
          </form>
        </section>

        <!-- Right Column: Briefing + Engine Settings -->
        <div class="right-stack">
          <section class="panel">
            <div class="panel-header">
              <h2 class="panel-title">📋 情報簡報</h2>
              <span class="pill neutral" id="active-provider-pill">Demo 試玩</span>
            </div>
            <div class="panel-body">
              <div id="status-container"></div>
              <div id="briefing-container"></div>
            </div>
          </section>

        </div>
      </div>
      </main>
      <dialog id="settings">
        <form method="dialog"><button aria-label="關閉設定">關閉</button></form>
          <section class="panel">
            <div class="panel-header">
              <h2 class="panel-title">引擎與記憶設定</h2>
            </div>
            <div class="panel-body">
              <div class="provider-tabs" id="provider-tabs">
                <button type="button" class="provider-tab" data-provider="demo">⚡ Demo 試玩</button>
                <button type="button" class="provider-tab" data-provider="gemini">✨ Gemini Flash</button>
                <button type="button" class="provider-tab" data-provider="groq">🚀 Groq</button>
                <button type="button" class="provider-tab" data-provider="webllm">🧠 WebLLM 本地</button>
              </div>

              <div class="field-grid" id="provider-config-fields"></div>

              <div class="field" style="margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--border);">
                <label for="window-size-slider">
                  <span>滑動記憶視窗大小（Sliding Window）</span>
                  <span class="slider-value" id="window-size-label">${config.windowSize} 輪</span>
                </label>
                <div class="slider-row">
                  <input id="window-size-slider" type="range" min="5" max="10" step="1" value="${config.windowSize}" />
                </div>
              </div>
            </div>
          </section>

      </dialog>
      <footer class="app-footer">
        <a href="https://github.com/qpoome/talk_human" rel="noopener noreferrer" target="_blank">GitHub ↗</a> · MIT · 為了人類和平
      </footer>
    </div>

    <!-- Skill Inspector Drawer -->
    <div class="drawer-backdrop" id="skill-drawer">
      <aside class="drawer" role="dialog" aria-modal="true" aria-label="Skill 規則庫檢視器">
        <div class="drawer-header">
          <div>
            <h3 style="margin: 0; font-size: 15px;">📜 動態 Skill 規則庫（shared/）</h3>
            <div style="font-size: 12px; color: var(--text-secondary);" id="drawer-filename">shared/skills/workplace.md</div>
          </div>
          <button type="button" class="btn-ghost btn-sm" id="btn-close-skills">關閉</button>
        </div>
        <div class="drawer-tabs" id="drawer-tabs"></div>
        <div class="drawer-body">
          <textarea class="skill-editor" id="skill-editor"></textarea>
        </div>
        <div class="drawer-footer">
          <span style="font-size: 12px; color: var(--text-muted);" id="drawer-status">修改將即時套用於本瀏覽器工作階段的 System Prompt</span>
          <div style="display: flex; gap: 8px;">
            <button type="button" class="btn-ghost btn-sm" id="btn-reset-skill">還原預設</button>
            <button type="button" class="btn-primary btn-sm" id="btn-save-skill">套用規則</button>
          </div>
        </div>
      </aside>
    </div>
  `;
}

appRoot.innerHTML = buildShellHtml();

const room = document.querySelector<HTMLElement>('#relay')!;
const analysis = document.querySelector<HTMLElement>('#analysis')!;
const updateRelay = mountRelay(room, config);
const settings = document.querySelector<HTMLDialogElement>('#settings')!;
document.querySelector<HTMLButtonElement>('#settings-open')!.onclick = () => settings.showModal();
const pages = document.querySelectorAll<HTMLButtonElement>('[data-page]');
function showPage(page: string) {
  pages.forEach(btn => btn.setAttribute('aria-pressed', String(btn.dataset.page === page)));
  room.hidden = page !== 'relay';
  analysis.hidden = !room.hidden;
}
pages.forEach(btn => btn.onclick = () => showPage(btn.dataset.page!));
showPage(location.hash === '#analysis' ? 'analysis' : 'relay');

// Element References
const memoryFeedEl = document.querySelector<HTMLDivElement>('#memory-feed')!;
const memoryBadgeEl = document.querySelector<HTMLSpanElement>('#memory-badge')!;
const composerFormEl = document.querySelector<HTMLFormElement>('#composer-form')!;
const messageInputEl = document.querySelector<HTMLTextAreaElement>('#message-input')!;
const submitBtnEl = document.querySelector<HTMLButtonElement>('#btn-submit')!;
const composerHintEl = document.querySelector<HTMLSpanElement>('#composer-hint')!;
const statusContainerEl = document.querySelector<HTMLDivElement>('#status-container')!;
const briefingContainerEl = document.querySelector<HTMLDivElement>('#briefing-container')!;
const providerFieldsEl = document.querySelector<HTMLDivElement>('#provider-config-fields')!;
const activeProviderPillEl = document.querySelector<HTMLSpanElement>('#active-provider-pill')!;
const windowSliderEl = document.querySelector<HTMLInputElement>('#window-size-slider')!;
const windowSizeLabelEl = document.querySelector<HTMLSpanElement>('#window-size-label')!;
const skillDrawerEl = document.querySelector<HTMLDivElement>('#skill-drawer')!;
const drawerTabsEl = document.querySelector<HTMLDivElement>('#drawer-tabs')!;
const drawerFilenameEl = document.querySelector<HTMLDivElement>('#drawer-filename')!;
const skillEditorEl = document.querySelector<HTMLTextAreaElement>('#skill-editor')!;
const drawerStatusEl = document.querySelector<HTMLSpanElement>('#drawer-status')!;
const saveSkillBtnEl = document.querySelector<HTMLButtonElement>('#btn-save-skill')!;
const resetSkillBtnEl = document.querySelector<HTMLButtonElement>('#btn-reset-skill')!;

function renderStatus(status: ProgressUpdate | null, errorMessage?: string): void {
  if (errorMessage) {
    statusContainerEl.innerHTML = `
      <div class="status-banner error">
        <strong>解析未完成</strong>
        <span>${escapeHtml(errorMessage)}</span>
      </div>
    `;
    return;
  }

  if (!status) {
    statusContainerEl.innerHTML = '';
    return;
  }

  const pct =
    typeof status.progress === 'number'
      ? Math.max(0, Math.min(100, Math.round(status.progress * 100)))
      : null;

  statusContainerEl.innerHTML = `
    <div class="status-banner">
      <span>⏳ ${escapeHtml(status.message)}${pct !== null ? ` (${pct}%)` : ''}</span>
      ${
        pct !== null
          ? `<div class="progress-track"><div class="progress-fill" style="width: ${pct}%"></div></div>`
          : ''
      }
    </div>
  `;
}

function syncMemoryUI(): void {
  document.querySelector('#btn-clear-memory')!.textContent = memory === personalMemory ? '清空紀錄' : '退出範例，回到我的對話';
  const allTurns = memory.getAllTurns();
  const windowSize = memory.getWindowSize();
  const activeCount = Math.min(allTurns.length, windowSize);
  memoryBadgeEl.textContent = `${activeCount} / ${windowSize} 輪${
    allTurns.length > windowSize ? ` (共 ${allTurns.length})` : ''
  }`;
  composerHintEl.textContent =
    composerSpeaker === 'other'
      ? `分析時會自動帶入最近 ${windowSize} 輪對話，避免單句斷章取義`
      : '補充你說過的話存入滑動視窗，讓下一句對方的潛台詞判讀更精準';

  memoryFeedEl.innerHTML = renderMemoryFeed(allTurns, windowSize, selectedTurnId);
  memoryFeedEl.scrollTop = memoryFeedEl.scrollHeight;
}

function syncBriefingUI(): void {
  briefingContainerEl.innerHTML = renderBriefingCard(activeOutput);
}

function syncProviderUI(): void {
  document.querySelectorAll<HTMLButtonElement>('#provider-tabs .provider-tab').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.provider === config.provider);
  });

  const providerLabels: Record<EngineProvider, string> = {
    demo: 'Demo 試玩（免 Key）',
    gemini: `Gemini · ${config.geminiModel}`,
    groq: `Groq · ${config.groqModel}`,
    webllm: `WebLLM · ${config.webllmModel}`,
  };
  updateRelay();
  document.querySelector('#provider-name')!.textContent = config.provider === 'demo' ? '離線試玩' : config.provider;
  activeProviderPillEl.textContent = providerLabels[config.provider];

  if (config.provider === 'demo') {
    providerFieldsEl.innerHTML = `
      <div class="field-hint" style="background: var(--bg-input); padding: 10px 12px; border-radius: 9px; border: 1px solid var(--border);">
        目前為 <strong>零設定離線試玩模式</strong>：內建 4 個經典職場／曖昧多輪情境與規則模擬器，方便立即體驗完整互動。<br />
        切換至 <strong>Gemini Flash</strong>、<strong>Groq</strong>（均有免費額度）或 <strong>WebLLM（純瀏覽器本地推論）</strong> 即可啟用真實 AI 引擎。
      </div>
    `;
    return;
  }

  if (config.provider === 'gemini') {
    const options = GEMINI_MODELS.map(
      (m) =>
        `<option value="${escapeHtml(m.id)}" ${m.id === config.geminiModel ? 'selected' : ''}>${escapeHtml(m.label)}</option>`
    ).join('');
    providerFieldsEl.innerHTML = `
      <div class="field">
        <label for="cfg-gemini-key">Gemini API Key</label>
        <input id="cfg-gemini-key" type="password" placeholder="AIza..." value="${escapeHtml(config.geminiApiKey)}" autocomplete="off" />
        <span class="field-hint">可於 <a href="https://aistudio.google.com/apikey" target="_blank" rel="noreferrer">Google AI Studio</a> 免費申請，金鑰僅儲存在你的瀏覽器 localStorage。</span>
      </div>
      <div class="field">
        <label for="cfg-gemini-model">模型選擇</label>
        <select id="cfg-gemini-model">${options}</select>
      </div>
    `;
    document.querySelector<HTMLInputElement>('#cfg-gemini-key')?.addEventListener('input', (e) => {
      config.geminiApiKey = (e.target as HTMLInputElement).value;
      saveConfig(config);
    });
    document.querySelector<HTMLSelectElement>('#cfg-gemini-model')?.addEventListener('change', (e) => {
      config.geminiModel = (e.target as HTMLSelectElement).value;
      saveConfig(config);
      syncProviderUI();
    });
    return;
  }

  if (config.provider === 'groq') {
    const options = GROQ_MODELS.map(
      (m) =>
        `<option value="${escapeHtml(m.id)}" ${m.id === config.groqModel ? 'selected' : ''}>${escapeHtml(m.label)}</option>`
    ).join('');
    providerFieldsEl.innerHTML = `
      <div class="field">
        <label for="cfg-groq-key">Groq API Key</label>
        <input id="cfg-groq-key" type="password" placeholder="gsk_..." value="${escapeHtml(config.groqApiKey)}" autocomplete="off" />
        <span class="field-hint">可於 <a href="https://console.groq.com/keys" target="_blank" rel="noreferrer">Groq Console</a> 免費取得，極速推論且支援 JSON 模式。</span>
      </div>
      <div class="field">
        <label for="cfg-groq-model">模型選擇</label>
        <select id="cfg-groq-model">${options}</select>
      </div>
    `;
    document.querySelector<HTMLInputElement>('#cfg-groq-key')?.addEventListener('input', (e) => {
      config.groqApiKey = (e.target as HTMLInputElement).value;
      saveConfig(config);
    });
    document.querySelector<HTMLSelectElement>('#cfg-groq-model')?.addEventListener('change', (e) => {
      config.groqModel = (e.target as HTMLSelectElement).value;
      saveConfig(config);
      syncProviderUI();
    });
    return;
  }

  // WebLLM
  const hasWebGPU = 'gpu' in navigator;
  const options = WEBLLM_MODELS.map(
    (m) =>
      `<option value="${escapeHtml(m.id)}" ${m.id === config.webllmModel ? 'selected' : ''}>${escapeHtml(m.label)}</option>`
  ).join('');
  providerFieldsEl.innerHTML = `
    <div class="field">
      <label for="cfg-webllm-model">
        <span>瀏覽器本地模型（WebGPU）</span>
        <span style="color: ${hasWebGPU ? 'var(--low)' : 'var(--high)'}; font-weight: 600;">
          ${hasWebGPU ? '● 已偵測到 WebGPU' : '● 未偵測到 WebGPU'}
        </span>
      </label>
      <select id="cfg-webllm-model">${options}</select>
      <span class="field-hint">
        對話完全留在你的電腦本地執行，無需 API Key。首次送出分析時會下載模型權重並快取於瀏覽器，建議使用 Chrome / Edge 桌機版。
      </span>
    </div>
  `;
  document.querySelector<HTMLSelectElement>('#cfg-webllm-model')?.addEventListener('change', (e) => {
    config.webllmModel = (e.target as HTMLSelectElement).value;
    saveConfig(config);
    syncProviderUI();
  });
}

function syncSkillDrawer(): void {
  const skills = getAllSkills();
  drawerTabsEl.innerHTML = [
    ...skills.map((s) => {
      const modifiedDot = isSkillModified(s.key) ? ' •' : '';
      return `
        <button type="button" class="btn-ghost btn-sm ${activeDrawerTab === s.key ? 'active' : ''}"
          style="${activeDrawerTab === s.key ? 'border-color: var(--accent); background: var(--accent-soft);' : ''}"
          data-skill-tab="${s.key}">
          ${escapeHtml(s.key)}.md${modifiedDot}
        </button>
      `;
    }),
    `
      <button type="button" class="btn-ghost btn-sm"
        style="${activeDrawerTab === 'schema' ? 'border-color: var(--accent); background: var(--accent-soft);' : ''}"
        data-skill-tab="schema">
        schema.json
      </button>
    `,
  ].join('');

  if (activeDrawerTab === 'schema') {
    drawerFilenameEl.textContent = 'shared/schema.json（唯讀統一輸出結構）';
    skillEditorEl.value = getSchemaJsonText();
    skillEditorEl.readOnly = true;
    saveSkillBtnEl.style.display = 'none';
    resetSkillBtnEl.style.display = 'none';
    drawerStatusEl.textContent = '三端共用的結構化輸出規範（JSON Schema）';
  } else {
    const skill = getSkill(activeDrawerTab);
    drawerFilenameEl.textContent = `${skill.filename}${isSkillModified(activeDrawerTab) ? '（已自訂微調）' : ''}`;
    skillEditorEl.value = skill.content;
    skillEditorEl.readOnly = false;
    saveSkillBtnEl.style.display = '';
    resetSkillBtnEl.style.display = '';
    drawerStatusEl.textContent = '可即時編輯規則並點擊「套用規則」測試不同 Prompt 風格';
  }
}

async function runAnalysisForMessage(text: string): Promise<void> {
  const trimmed = text.trim();
  if (!trimmed || isRunning) return;

  threadSelect.disabled = modeSelect.disabled = true;
  isRunning = true;
  submitBtnEl.disabled = true;
  submitBtnEl.textContent = '解析中…';
  renderStatus({ stage: 'analyzing', message: '準備分析上下文與動態規則…' });

  const newTurn = memory.addTurn('other', trimmed);
  selectedTurnId = newTurn.id;
  syncMemoryUI();

  try {
    const output = await analyzeConversation(
      trimmed,
      memory,
      currentMode,
      config,
      newTurn.id,
      (update) => renderStatus(update)
    );
    memory.attachAnalysis(newTurn.id, output);
    activeOutput = output;
    renderStatus(null);
    syncMemoryUI();
    syncBriefingUI();
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    renderStatus(null, msg);
  } finally {
    threadSelect.disabled = modeSelect.disabled = false;
    isRunning = false;
    submitBtnEl.disabled = false;
    submitBtnEl.textContent = composerSpeaker === 'other' ? '透視潛台詞' : '加入記憶視窗';
  }
}

const modeSelect = document.querySelector<HTMLSelectElement>('#mode')!;
const threadSelect = document.querySelector<HTMLSelectElement>('#thread')!;
modeSelect.onchange = () => { currentMode = modeSelect.value; };
function restoreThread() {
  const latest = memory.getAllTurns().reverse().find(turn => turn.analysis);
  selectedTurnId = latest?.id ?? null;
  activeOutput = latest?.analysis ?? null;
  messageInputEl.value = '';
  renderStatus(null);
  syncMemoryUI();
  syncBriefingUI();
}
threadSelect.onchange = () => {
  const key = threadSelect.value === 'legacy' ? undefined : 'talk-human:room:' + threadSelect.value;
  personalMemory = memory = new SlidingWindowMemory(config.windowSize, key);
  restoreThread();
};

// Event Listeners — Speaker Role Toggle
document.querySelectorAll<HTMLButtonElement>('[data-speaker]').forEach((btn) => {
  btn.addEventListener('click', () => {
    composerSpeaker = btn.dataset.speaker as SpeakerRole;
    document.querySelectorAll<HTMLButtonElement>('[data-speaker]').forEach((b) => {
      b.classList.toggle('active', b.dataset.speaker === composerSpeaker);
    });
    if (composerSpeaker === 'other') {
      messageInputEl.placeholder = '貼上對方剛傳來的訊息…（Ctrl + Enter 送出）';
      submitBtnEl.textContent = '透視潛台詞';
    } else {
      messageInputEl.placeholder = '輸入你剛才回覆或說過的話，補充到短期記憶上下文中…';
      submitBtnEl.textContent = '加入記憶視窗';
    }
    syncMemoryUI();
  });
});

// Event Listeners — Presets
document.querySelector('#preset-list')?.addEventListener('click', (e) => {
  const chip = (e.target as HTMLElement).closest<HTMLButtonElement>('[data-preset-id]');
  if (!chip || isRunning) return;
  const preset = PRESET_SCENARIOS.find((p) => p.id === chip.dataset.presetId);
  if (!preset) return;

  modeSelect.value = currentMode = 'auto';
  memory = new SlidingWindowMemory(config.windowSize, null);
  memory.replaceAll(preset.history);
  document.querySelector<HTMLButtonElement>('[data-speaker="other"]')!.click();
  activeOutput = null;
  selectedTurnId = null;
  renderStatus(null);
  syncMemoryUI();
  syncBriefingUI();

  if (config.provider === 'demo') {
    messageInputEl.value = '';
    void runAnalysisForMessage(preset.latestMessage);
  } else {
    messageInputEl.value = preset.latestMessage;
    messageInputEl.focus();
  }
});

// Event Listeners — Composer Submit
composerFormEl.addEventListener('submit', (e) => {
  e.preventDefault();
  const text = messageInputEl.value.trim();
  if (!text || isRunning) return;

  if (composerSpeaker === 'me') {
    memory.addTurn('me', text);
    messageInputEl.value = '';
    syncMemoryUI();
    return;
  }

  messageInputEl.value = '';
  void runAnalysisForMessage(text);
});

messageInputEl.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
    e.preventDefault();
    composerFormEl.requestSubmit();
  }
});

// Event Listeners — Memory Feed Actions
memoryFeedEl.addEventListener('click', (e) => {
  const btn = (e.target as HTMLElement).closest<HTMLButtonElement>('[data-action]');
  if (!btn) return;
  if (isRunning) return;
  const turnId = btn.dataset.turnId;
  if (!turnId) return;

  if (btn.dataset.action === 'delete-turn') {
    memory.removeTurn(turnId);
    if (selectedTurnId === turnId) {
      selectedTurnId = null;
      activeOutput = null;
      syncBriefingUI();
    }
    syncMemoryUI();
    return;
  }

  if (btn.dataset.action === 'view-briefing') {
    const turn = memory.getAllTurns().find((t) => t.id === turnId);
    if (turn?.analysis) {
      selectedTurnId = turn.id;
      activeOutput = turn.analysis;
      renderStatus(null);
      syncMemoryUI();
      syncBriefingUI();
    }
  }
});

document.querySelector('#btn-clear-memory')?.addEventListener('click', () => {
  if (isRunning) return;
  if (memory !== personalMemory) {
    memory = personalMemory;
    memory.setWindowSize(config.windowSize);
    restoreThread();
    return;
  } else {
    memory.clear();
  }
  activeOutput = null;
  selectedTurnId = null;
  renderStatus(null);
  syncMemoryUI();
  syncBriefingUI();
});

// Event Listeners — Briefing Reply Copy / Adopt / Export PNG
briefingContainerEl.addEventListener('click', async (e) => {
  const btn = (e.target as HTMLElement).closest<HTMLButtonElement>('[data-action]');
  if (!btn || !activeOutput) return;

  if (btn.dataset.action === 'export-png') {
    exportBriefingCardPng(activeOutput);
    const original = btn.textContent;
    btn.textContent = '已匯出 PNG ✓';
    setTimeout(() => {
      btn.textContent = original;
    }, 1600);
    return;
  }

  const idx = Number(btn.dataset.replyIndex);
  const reply = activeOutput.briefing.suggested_replies[idx];
  if (!reply) return;

  if (btn.dataset.action === 'copy-reply') {
    try {
      await navigator.clipboard.writeText(reply.text);
      const original = btn.textContent;
      btn.textContent = '已複製 ✓';
      setTimeout(() => {
        btn.textContent = original;
      }, 1500);
    } catch {
      btn.textContent = '請手動複製';
    }
    return;
  }

  if (btn.dataset.action === 'adopt-reply') {
    memory.addTurn('me', reply.text);
    syncMemoryUI();
    const original = btn.textContent;
    btn.textContent = '已存入 ✓';
    setTimeout(() => {
      btn.textContent = original;
    }, 1500);
  }
});

// Event Listeners — Provider Switch & Window Slider
document.querySelector('#provider-tabs')?.addEventListener('click', (e) => {
  const tab = (e.target as HTMLElement).closest<HTMLButtonElement>('[data-provider]');
  if (!tab) return;
  config.provider = tab.dataset.provider as EngineProvider;
  saveConfig(config);
  syncProviderUI();
});

windowSliderEl.addEventListener('input', () => {
  const size = Number(windowSliderEl.value);
  config.windowSize = size;
  memory.setWindowSize(size);
  windowSizeLabelEl.textContent = `${size} 輪`;
  saveConfig(config);
  syncMemoryUI();
});

// Event Listeners — Skill Drawer
document.querySelector('#btn-open-skills')?.addEventListener('click', () => {
  syncSkillDrawer();
  skillDrawerEl.classList.add('open');
});

document.querySelector('#btn-close-skills')?.addEventListener('click', () => {
  skillDrawerEl.classList.remove('open');
});

skillDrawerEl.addEventListener('click', (e) => {
  if (e.target === skillDrawerEl) {
    skillDrawerEl.classList.remove('open');
  }
});

drawerTabsEl.addEventListener('click', (e) => {
  const btn = (e.target as HTMLElement).closest<HTMLButtonElement>('[data-skill-tab]');
  if (!btn) return;
  activeDrawerTab = btn.dataset.skillTab as SkillKey | 'schema';
  syncSkillDrawer();
});

saveSkillBtnEl.addEventListener('click', () => {
  if (activeDrawerTab === 'schema') return;
  setSkillOverride(activeDrawerTab, skillEditorEl.value);
  syncSkillDrawer();
  drawerStatusEl.textContent = `✓ 已套用 ${activeDrawerTab}.md（下次解析即時生效）`;
});

resetSkillBtnEl.addEventListener('click', () => {
  if (activeDrawerTab === 'schema') return;
  resetSkillOverride(activeDrawerTab);
  syncSkillDrawer();
  drawerStatusEl.textContent = `已還原預設 ${activeDrawerTab}.md`;
});

// Initial render
syncProviderUI();
syncMemoryUI();
syncBriefingUI();

import { mountDecoders, type DecoderState } from './ui/decoders';
import './style.css';
import './relay.css';
import { languages, locale, setLocale, t, type Locale } from './core/i18n';
import { icon, logo, mountRelay, type RelaySnapshot } from './ui/relay';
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
import { getPresets } from './data/presets';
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
const decoderState: DecoderState = {mode: 'office', drafts: {}};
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
  throw new Error('Missing #app');
}

function buildShellHtml(): string {
  const presetsHtml = getPresets().map(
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
        <div class="brand">${logo}<h1>${t('brand')}</h1>${locale === 'zh-TW' ? '<span>talk human</span>' : ''}</div>
        <nav aria-label="${t('nav')}">
          <button data-page="relay">${icon('swap')}${t('relay')}</button>
          <button data-page="analysis">${icon('bubble')}${t('analysis')}</button>
          <button data-page="decoders">${icon('book')}${t('lensNav')}</button>
        </nav>
        <div class="preferences">
          <select id="language" aria-label="${t('language')}">
            ${Object.entries(languages).map(([key, label]) => `<option value="${key}" ${key === locale ? 'selected' : ''}>${label}</option>`).join('')}
          </select>
          <button type="button" id="settings-open" aria-label="${t('settings')}" title="${t('settings')}">${icon('tune')}<span id="provider-name"></span></button>
        </div>
      </header>

      <main id="relay"></main>
      <main id="decoders" hidden></main>
      <main id="analysis" hidden>
        <div class="topbar-controls">
          <label>${t('scene')}
            <select id="mode">
              <option value="auto">${t('detect')}</option>
              ${modes.map(key => `<option value="${key}">${escapeHtml(getSkill(key).title)}</option>`).join('')}
            </select>
          </label>
          <label>${t('thread')}
            <select id="thread">
              <option value="1">${t('one')}</option>
              <option value="2">${t('two')}</option>
              <option value="3">${t('three')}</option>
              <option value="legacy">${t('legacy')}</option>
            </select>
          </label>
          <button type="button" class="btn-ghost" id="btn-open-skills">📜 ${t('skills')}</button>
        </div>
      <div class="workspace-grid">
        <!-- Left Column: Short-term Memory + Input -->
        <section class="panel">
          <div class="panel-header">
            <h2 class="panel-title">
              <span>🧠 ${t('history')}</span>
              <span class="pill neutral" id="memory-badge"></span>
            </h2>
            <button type="button" class="btn-ghost btn-sm" id="btn-clear-memory">${t('clear')}</button>
          </div>

          <div class="preset-section">
            <div class="preset-label">${t('examples')}</div>
            <div class="preset-list" id="preset-list">${presetsHtml}</div>
          </div>

          <div class="memory-feed" id="memory-feed"></div>

          <form class="composer" id="composer-form">
            <div class="composer-top">
              <div class="segmented" role="group" aria-label="${t('speaker')}">
                <button type="button" class="segmented-btn active" data-speaker="other">${t('received')}</button>
                <button type="button" class="segmented-btn" data-speaker="me">${t('sent')}</button>
              </div>
            </div>
            <textarea
              id="message-input"
              class="composer-textarea"
              placeholder="${t('placeholder')}"
            ></textarea>
            <div class="composer-footer">
              <span class="composer-hint" id="composer-hint"></span>
              <button type="submit" class="btn-primary" id="btn-submit">${t('analyze')}</button>
            </div>
          </form>
        </section>

        <!-- Right Column: Briefing + Engine Settings -->
        <div class="right-stack">
          <section class="panel">
            <div class="panel-header">
              <h2 class="panel-title">📋 ${t('brief')}</h2>
              <span class="pill neutral" id="active-provider-pill">${t('demo')}</span>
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
        <form method="dialog"><button aria-label="${t('closeSettings')}">${t('close')}</button></form>
          <section class="panel">
            <div class="panel-header">
              <h2 class="panel-title">${t('settingsTitle')}</h2>
            </div>
            <div class="panel-body">
              <div class="provider-tabs" id="provider-tabs">
                <button type="button" class="provider-tab" data-provider="demo">⚡ ${t('demo')}</button>
                <button type="button" class="provider-tab" data-provider="gemini">✨ Gemini Flash</button>
                <button type="button" class="provider-tab" data-provider="groq">🚀 Groq</button>
                <button type="button" class="provider-tab" data-provider="webllm">🧠 ${t('localModel')}</button>
              </div>

              <div class="field-grid" id="provider-config-fields"></div>

              <div class="field" style="margin-top: 14px; padding-top: 12px; border-top: 1px solid var(--border);">
                <label for="window-size-slider">
                  <span>${t('window')}</span>
                  <span class="slider-value" id="window-size-label">${t('count', {count: config.windowSize})}</span>
                </label>
                <div class="slider-row">
                  <input id="window-size-slider" type="range" min="5" max="10" step="1" value="${config.windowSize}" />
                </div>
              </div>
            </div>
          </section>

      </dialog>
      <footer class="app-footer">
        <a href="https://github.com/qpoome/talk_human" rel="noopener noreferrer" target="_blank">GitHub ↗</a> · MIT · ${t('tagline')}
      </footer>
    </div>

    <!-- Skill Inspector Drawer -->
    <div class="drawer-backdrop" id="skill-drawer">
      <aside class="drawer" role="dialog" aria-modal="true" aria-label="${t('inspector')}">
        <div class="drawer-header">
          <div>
            <h3 style="margin: 0; font-size: 15px;">📜 ${t('library')}</h3>
            <div style="font-size: 12px; color: var(--text-secondary);" id="drawer-filename">${getSkill('workplace').filename}</div>
          </div>
          <button type="button" class="btn-ghost btn-sm" id="btn-close-skills">${t('close')}</button>
        </div>
        <div class="drawer-tabs" id="drawer-tabs"></div>
        <div class="drawer-body">
          <textarea class="skill-editor" id="skill-editor"></textarea>
        </div>
        <div class="drawer-footer">
          <span style="font-size: 12px; color: var(--text-muted);" id="drawer-status">${t('session')}</span>
          <div style="display: flex; gap: 8px;">
            <button type="button" class="btn-ghost btn-sm" id="btn-reset-skill">${t('reset')}</button>
            <button type="button" class="btn-primary btn-sm" id="btn-save-skill">${t('apply')}</button>
          </div>
        </div>
      </aside>
    </div>
  `;
}

let refreshTally: () => void;
function mountApp(root: HTMLElement, page = ['#analysis', '#decoders'].includes(location.hash) ? location.hash.slice(1) : 'relay',
  thread = '1', draft = '', savedRelay?: RelaySnapshot) {
  document.documentElement.lang = locale;
  document.title = t('title');
  document.querySelector('meta[property="og:title"]')?.setAttribute('content', t('title'));
  document.querySelector('meta[property="og:description"]')?.setAttribute('content', t('description'));
  document.querySelector('meta[name="description"]')?.setAttribute('content', t('description'));
  root.innerHTML = buildShellHtml();

  const room = document.querySelector<HTMLElement>('#relay')!;
  const analysis = document.querySelector<HTMLElement>('#analysis')!;
  const relay = mountRelay(room, config, savedRelay);
  refreshTally = relay.refreshScore;
  const decoderPage = document.querySelector<HTMLElement>('#decoders')!;
  const decoders = mountDecoders(decoderPage, relay.lastLine, decoderState);
  const settings = document.querySelector<HTMLDialogElement>('#settings')!;
  document.querySelector<HTMLButtonElement>('#settings-open')!.onclick = () => settings.showModal();
  const pages = document.querySelectorAll<HTMLButtonElement>('[data-page]');
  function showPage(page: string) {
    pages.forEach(btn => btn.setAttribute('aria-pressed', String(btn.dataset.page === page)));
    room.hidden = page !== 'relay';
    analysis.hidden = page !== 'analysis';
    decoderPage.hidden = page !== 'decoders';
    if (!decoderPage.hidden) decoders.refresh();
    if (!room.hidden) relay.refreshScore();
  }
  pages.forEach(btn => btn.onclick = () => {
    page = btn.dataset.page!;
    history.replaceState(null, '', location.pathname + location.search + (page === 'relay' ? '' : '#' + page));
    showPage(page);
  });
  showPage(page);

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
          <strong>${t('analysisError')}</strong>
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
    document.querySelector('#btn-clear-memory')!.textContent = memory === personalMemory ? t('clear') : t('exit');
    const allTurns = memory.getAllTurns();
    const windowSize = memory.getWindowSize();
    const activeCount = Math.min(allTurns.length, windowSize);
    memoryBadgeEl.textContent = `${activeCount} / ${t('count', {count: windowSize})}` +
      (allTurns.length > windowSize ? t('total', {count: allTurns.length}) : '');
    composerHintEl.textContent =
      composerSpeaker === 'other'
        ? t('contextHint', {count: windowSize})
        : t('addHint');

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
      demo: t('demoLabel'),
      gemini: `Gemini · ${config.geminiModel}`,
      groq: `Groq · ${config.groqModel}`,
      webllm: `WebLLM · ${config.webllmModel}`,
    };
    relay.updateProvider();
    document.querySelector('#provider-name')!.textContent = config.provider === 'demo' ? t('offline') : config.provider;
    activeProviderPillEl.textContent = providerLabels[config.provider];

    if (config.provider === 'demo') {
      providerFieldsEl.innerHTML = `
        <div class="field-hint" style="background: var(--bg-input); padding: 10px 12px; border-radius: 9px; border: 1px solid var(--border);">
          ${t('demoInfo')}<br />${t('otherModels')}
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
          <span class="field-hint">${t('getKey')} <a href="https://aistudio.google.com/apikey" target="_blank" rel="noreferrer">Google AI Studio</a> · ${t('keyStorage')}</span>
        </div>
        <div class="field">
          <label for="cfg-gemini-model">${t('model')}</label>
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
          <span class="field-hint">${t('getKey')} <a href="https://console.groq.com/keys" target="_blank" rel="noreferrer">Groq Console</a> · ${t('keyStorage')}</span>
        </div>
        <div class="field">
          <label for="cfg-groq-model">${t('model')}</label>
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
          <span>${t('gpuModel')}</span>
          <span style="color: ${hasWebGPU ? 'var(--low)' : 'var(--high)'}; font-weight: 600;">
            ${hasWebGPU ? t('gpuYes') : t('gpuNo')}
          </span>
        </label>
        <select id="cfg-webllm-model">${options}</select>
        <span class="field-hint">
          ${t('gpuHint')}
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
      drawerFilenameEl.textContent = t('schemaFile');
      skillEditorEl.value = getSchemaJsonText();
      skillEditorEl.readOnly = true;
      saveSkillBtnEl.style.display = 'none';
      resetSkillBtnEl.style.display = 'none';
      drawerStatusEl.textContent = t('schemaInfo');
    } else {
      const skill = getSkill(activeDrawerTab);
      drawerFilenameEl.textContent = `${skill.filename}${isSkillModified(activeDrawerTab) ? t('modified') : ''}`;
      skillEditorEl.value = skill.content;
      skillEditorEl.readOnly = false;
      saveSkillBtnEl.style.display = '';
      resetSkillBtnEl.style.display = '';
      drawerStatusEl.textContent = t('edit');
    }
  }

  async function runAnalysisForMessage(text: string): Promise<void> {
    const trimmed = text.trim();
    if (!trimmed || isRunning) return;

    language.disabled = threadSelect.disabled = modeSelect.disabled = true;
    isRunning = true;
    submitBtnEl.disabled = true;
    submitBtnEl.textContent = t('analyzing');
    renderStatus({ stage: 'analyzing', message: t('preparing') });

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
      language.disabled = threadSelect.disabled = modeSelect.disabled = false;
      isRunning = false;
      submitBtnEl.disabled = false;
      submitBtnEl.textContent = composerSpeaker === 'other' ? t('analyze') : t('remember');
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
        messageInputEl.placeholder = t('placeholder');
        submitBtnEl.textContent = t('analyze');
      } else {
        messageInputEl.placeholder = t('minePlaceholder');
        submitBtnEl.textContent = t('remember');
      }
      syncMemoryUI();
    });
  });

  // Event Listeners — Presets
  document.querySelector('#preset-list')?.addEventListener('click', (e) => {
    const chip = (e.target as HTMLElement).closest<HTMLButtonElement>('[data-preset-id]');
    if (!chip || isRunning) return;
    const preset = getPresets().find((p) => p.id === chip.dataset.presetId);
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
      btn.textContent = t('exported');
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
        btn.textContent = t('copied');
        setTimeout(() => {
          btn.textContent = original;
        }, 1500);
      } catch {
        btn.textContent = t('manualCopy');
      }
      return;
    }

    if (btn.dataset.action === 'adopt-reply') {
      memory.addTurn('me', reply.text);
      syncMemoryUI();
      const original = btn.textContent;
      btn.textContent = t('saved');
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
    windowSizeLabelEl.textContent = t('count', {count: size});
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
    drawerStatusEl.textContent = t('applied', {file: activeDrawerTab});
  });

  resetSkillBtnEl.addEventListener('click', () => {
    if (activeDrawerTab === 'schema') return;
    resetSkillOverride(activeDrawerTab);
    syncSkillDrawer();
    drawerStatusEl.textContent = t('restored', {file: activeDrawerTab});
  });

  const language = document.querySelector<HTMLSelectElement>('#language')!;
  language.onchange = () => {
    if (isRunning || relay.busy()) {
      language.value = locale;
      return;
    }
    const snapshot = relay.snapshot();
    setLocale(language.value as Locale);
    mountApp(root, page, threadSelect.value, messageInputEl.value, snapshot);
  };
  threadSelect.value = thread;
  modeSelect.value = currentMode;
  messageInputEl.value = draft;
  if (composerSpeaker === 'me') document.querySelector<HTMLButtonElement>('[data-speaker="me"]')!.click();

  // Initial render
  syncProviderUI();
  syncMemoryUI();
  syncBriefingUI();
}

// Refresh the daily tally on a date change or after a save in another tab.
function updateDay() {
  if (!document.hidden) refreshTally();
}
window.addEventListener('storage', updateDay);
document.addEventListener('visibilitychange', updateDay);
window.setInterval(updateDay, 60000);

mountApp(appRoot);

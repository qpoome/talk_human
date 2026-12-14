import { locale, t } from '../core/i18n';
import { modes, getSkill } from '../core/skills';
import type { AnalysisOutput, MemoryTurn } from '../types';

export function escapeHtml(str: string): string {
  return str
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

export function renderMemoryFeed(
  turns: MemoryTurn[],
  windowSize: number,
  selectedTurnId: string | null
): string {
  if (turns.length === 0) {
    return `
      <div class="memory-empty">
        ${t('empty')}<br />
        ${t('start')}
      </div>
    `;
  }

  const cutoffIndex = Math.max(0, turns.length - windowSize);

  return turns
    .map((turn, index) => {
      const inWindow = index >= cutoffIndex;
      const isSelected = turn.id === selectedTurnId;
      const speakerLabel = turn.speaker === 'other' ? t('them') : t('me');
      const timeText = new Date(turn.timestamp).toLocaleTimeString(locale, {
        hour: '2-digit',
        minute: '2-digit',
      });

      const hasBriefing = Boolean(turn.analysis);
      const modeTag = turn.analysis
        ? t('analyzed')
        : '';

      return `
        <div class="turn-row ${turn.speaker} ${inWindow ? '' : 'out-of-window'} ${isSelected ? 'selected' : ''}" data-turn-id="${escapeHtml(turn.id)}">
          <div class="turn-meta">
            <span>${speakerLabel} · ${timeText}</span>
            ${!inWindow ? `<span>· ${t('excluded')}</span>` : ''}
            <span class="turn-actions">
              ${
                hasBriefing
                  ? `<button type="button" class="turn-link" data-action="view-briefing" data-turn-id="${escapeHtml(turn.id)}">${modeTag}</button>`
                  : ''
              }
              <button type="button" class="turn-del" title="${t('remove')}" data-action="delete-turn" data-turn-id="${escapeHtml(turn.id)}">&times;</button>
            </span>
          </div>
          <div class="turn-bubble">${escapeHtml(turn.text)}</div>
        </div>
      `;
    })
    .join('');
}

export function renderBriefingCard(output: AnalysisOutput | null): string {
  if (!output) {
    return `
      <div class="briefing-placeholder">
        <div style="font-size: 32px;">🔍</div>
        <h3>${t('waiting')}</h3>
        <p>
          ${t('waitingInfo')}
        </p>
      </div>
    `;
  }

  const { briefing, router, modelLabel, latencyMs, windowTurnsUsed } = output;
  const isDating = briefing.detected_mode === 'dating';
  const modeClass = isDating ? 'dating' : 'workplace';
  const modeLabel = modes.includes(briefing.detected_mode) ? escapeHtml(getSkill(briefing.detected_mode).title) : t('legacy');

  const routerBanner = router
    ? `
      <div class="router-note">
        <strong>${t('router')}</strong>
        <code>${escapeHtml(router.mode)}</code> · ${t('confidence')} ${router.confidence}% · ${escapeHtml(router.reason)}
      </div>
    `
    : '';

  const actionItemsHtml = briefing.action_items
    .map((item) => `<li>${escapeHtml(item)}</li>`)
    .join('');

  const radarHtml = briefing.radar
    .map(
      (item) => `
        <div class="radar-item">
          <div class="radar-top">
            <span class="radar-label">${escapeHtml(item.label)}</span>
            <span class="radar-score ${item.level}">${item.score}%</span>
          </div>
          <div class="radar-bar">
            <div class="radar-bar-fill ${item.level}" style="width: ${item.score}%"></div>
          </div>
          ${item.note ? `<div class="radar-note">${escapeHtml(item.note)}</div>` : ''}
        </div>
      `
    )
    .join('');

  const repliesHtml = briefing.suggested_replies
    .map(
      (reply, idx) => `
        <div class="reply-card ${modeClass}">
          <div class="reply-header">
            <span class="reply-style">${escapeHtml(reply.style)}</span>
            <div class="reply-actions">
              <button type="button" class="btn-ghost btn-sm" data-action="copy-reply" data-reply-index="${idx}">
                ${t('copy')}
              </button>
              <button type="button" class="btn-ghost btn-sm" data-action="adopt-reply" data-reply-index="${idx}" title="${t('adoptHint')}">
                ${t('adopt')}
              </button>
            </div>
          </div>
          <p class="reply-text">${escapeHtml(reply.text)}</p>
        </div>
      `
    )
    .join('');

  return `
    <div class="briefing-meta" style="justify-content: space-between;">
      <div style="display:flex; flex-wrap:wrap; align-items:center; gap:8px;">
        <span class="pill ${modeClass}">${modeLabel}</span>
        <span class="pill neutral">${escapeHtml(modelLabel)}</span>
        <span class="pill neutral">${latencyMs} ms · ${t('context')} ${windowTurnsUsed}</span>
      </div>
      <button type="button" class="btn-ghost btn-sm" data-action="export-png" title="${t('hideRaw')}">
        📸 ${t('exportCard')}
      </button>
    </div>

    ${routerBanner}

    <div class="briefing-section">
      <h4 class="section-heading">📌 ${t('literal')}</h4>
      <div class="truth-box ${modeClass}">${escapeHtml(briefing.truth)}</div>
    </div>

    <div class="briefing-section">
      <h4 class="section-heading">🎯 ${t('interpret')}</h4>
      <div class="intent-box">
        <div>${escapeHtml(briefing.core_intent)}</div>
        <ul class="action-list">${actionItemsHtml}</ul>
      </div>
    </div>

    <div class="briefing-section">
      <details><summary>📊 ${t('radar')}${t('entertainment')}</summary>
      <div class="radar-grid">${radarHtml}</div></details>
    </div>

    <div class="briefing-section">
      <h4 class="section-heading">💬 ${t('suggestions')}</h4>
      <div class="reply-list">${repliesHtml}</div>
    </div>
  `;
}

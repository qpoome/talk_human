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
        尚無對話脈絡。<br />
        點選上方「快速範例」立即體驗，或直接在下方貼上對方訊息開始透視。
      </div>
    `;
  }

  const cutoffIndex = Math.max(0, turns.length - windowSize);

  return turns
    .map((turn, index) => {
      const inWindow = index >= cutoffIndex;
      const isSelected = turn.id === selectedTurnId;
      const speakerLabel = turn.speaker === 'other' ? '對方' : '我方';
      const timeText = new Date(turn.timestamp).toLocaleTimeString('zh-TW', {
        hour: '2-digit',
        minute: '2-digit',
      });

      const hasBriefing = Boolean(turn.analysis);
      const modeTag = turn.analysis
        ? '已解析'
        : '';

      return `
        <div class="turn-row ${turn.speaker} ${inWindow ? '' : 'out-of-window'} ${isSelected ? 'selected' : ''}" data-turn-id="${escapeHtml(turn.id)}">
          <div class="turn-meta">
            <span>${speakerLabel} · ${timeText}</span>
            ${!inWindow ? '<span>· 已移出滑動視窗</span>' : ''}
            <span class="turn-actions">
              ${
                hasBriefing
                  ? `<button type="button" class="turn-link" data-action="view-briefing" data-turn-id="${escapeHtml(turn.id)}">${modeTag}</button>`
                  : ''
              }
              <button type="button" class="turn-del" title="刪除此輪紀錄" data-action="delete-turn" data-turn-id="${escapeHtml(turn.id)}">&times;</button>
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
        <h3>等待輸入對話以產出情報簡報</h3>
        <p>
          貼上讓你煩躁的職場訊息或看不懂的曖昧對話，系統會結合短期記憶視窗與動態 Skill 規則庫，幫你過濾雜訊並給出高情商回覆。
        </p>
      </div>
    `;
  }

  const { briefing, router, modelLabel, latencyMs, windowTurnsUsed } = output;
  const isDating = briefing.detected_mode === 'dating';
  const modeClass = isDating ? 'dating' : 'workplace';
  const modeLabel = modes.includes(briefing.detected_mode) ? escapeHtml(getSkill(briefing.detected_mode).title) : '舊版紀錄';

  const routerBanner = router
    ? `
      <div class="router-note">
        <strong>Auto Router（router.md）</strong> 判定為
        <code>${escapeHtml(router.mode)}</code>（信心度 ${router.confidence}%）：${escapeHtml(router.reason)}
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
                複製
              </button>
              <button type="button" class="btn-ghost btn-sm" data-action="adopt-reply" data-reply-index="${idx}" title="將此回覆記為我方已傳送，加入滑動視窗上下文">
                存入對話記憶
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
        <span class="pill neutral">${latencyMs} ms · 上下文 ${windowTurnsUsed} 輪</span>
      </div>
      <button type="button" class="btn-ghost btn-sm" data-action="export-png" title="自動隱藏原始對話，只匯出雷達與簡報圖卡">
        📸 匯出分享圖卡
      </button>
    </div>

    ${routerBanner}

    <div class="briefing-section">
      <h4 class="section-heading">📌 字面重點</h4>
      <div class="truth-box ${modeClass}">${escapeHtml(briefing.truth)}</div>
    </div>

    <div class="briefing-section">
      <h4 class="section-heading">🎯 可能解讀與下一步</h4>
      <div class="intent-box">
        <div>${escapeHtml(briefing.core_intent)}</div>
        <ul class="action-list">${actionItemsHtml}</ul>
      </div>
    </div>

    <div class="briefing-section">
      <details><summary>📊 情緒／訊號雷達（娛樂參考）</summary>
      <div class="radar-grid">${radarHtml}</div></details>
    </div>

    <div class="briefing-section">
      <h4 class="section-heading">💬 高情商推薦回覆</h4>
      <div class="reply-list">${repliesHtml}</div>
    </div>
  `;
}

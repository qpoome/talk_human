import { t } from '../core/i18n';
import { modes, getSkill } from '../core/skills';
import type { AnalysisOutput } from '../types';

const FONT_FAMILY = "system-ui, 'Segoe UI', 'Microsoft JhengHei', sans-serif";

function wrapText(
  ctx: CanvasRenderingContext2D,
  text: string,
  maxWidth: number
): string[] {
  const lines: string[] = [];
  const paragraphs = text.split('\n');
  for (const para of paragraphs) {
    let current = '';
    // Keep English words together and wrap CJK one character at a time.
    for (const token of para.match(/[a-zA-Z0-9’'-]+|./gu) ?? []) {
      if (current && ctx.measureText(current + token).width > maxWidth) {
        lines.push(current.trimEnd());
        current = '';
      }
      if (!current && !token.trim()) continue;
      for (const ch of token) {
        if (current && ctx.measureText(current + ch).width > maxWidth) {
          lines.push(current);
          current = '';
        }
        current += ch;
      }
    }
    if (current) lines.push(current);
  }
  return lines.length > 0 ? lines : [''];
}

function drawRoundedRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number
): void {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

/**
 * Renders a privacy-safe (original chat omitted) retina PNG briefing card
 * for sharing on Threads / LINE / X / Discord with zero external dependencies.
 */
export function exportBriefingCardPng(output: AnalysisOutput): void {
  const { briefing } = output;
  const isDating = briefing.detected_mode === 'dating';

  const width = 760;
  const pad = 40;
  const contentW = width - pad * 2;
  const dpr = 2;

  // Measure dynamic height first using an offscreen context
  const measureCanvas = document.createElement('canvas');
  const mctx = measureCanvas.getContext('2d');
  if (!mctx) return;

  mctx.font = `700 22px ${FONT_FAMILY}`;
  const truthLines = wrapText(mctx, briefing.truth, contentW - 36);

  mctx.font = `400 16px ${FONT_FAMILY}`;
  const intentLines = wrapText(mctx, briefing.core_intent, contentW - 36);

  const repliesToShow = briefing.suggested_replies.slice(0, 2);
  const replyBlocks = repliesToShow.map((r) => {
    mctx.font = `400 15px ${FONT_FAMILY}`;
    return {
      style: r.style,
      lines: wrapText(mctx, r.text, contentW - 36),
    };
  });

  const truthBoxH = 28 + truthLines.length * 32 + 16;
  const intentBoxH = 26 + intentLines.length * 24 + 14;
  const radarH = briefing.radar.length * 56;
  const repliesH = replyBlocks.reduce(
    (sum, b) => sum + (42 + b.lines.length * 22 + 16) + 12,
    0
  );

  const totalHeight =
    pad +
    64 + // header
    32 +
    truthBoxH +
    28 +
    30 +
    intentBoxH +
    28 +
    30 +
    radarH +
    24 +
    30 +
    repliesH +
    46 + // footer
    pad;

  const canvas = document.createElement('canvas');
  canvas.width = width * dpr;
  canvas.height = totalHeight * dpr;
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  ctx.scale(dpr, dpr);

  // Background gradient
  const bgGrad = ctx.createLinearGradient(0, 0, width, totalHeight);
  bgGrad.addColorStop(0, '#13192a');
  bgGrad.addColorStop(1, '#0a0d14');
  ctx.fillStyle = bgGrad;
  ctx.fillRect(0, 0, width, totalHeight);

  // Subtle border frame
  drawRoundedRect(ctx, 16, 16, width - 32, totalHeight - 32, 22);
  ctx.strokeStyle = isDating ? 'rgba(251, 113, 133, 0.35)' : 'rgba(99, 102, 241, 0.38)';
  ctx.lineWidth = 1.5;
  ctx.stroke();

  let y = pad;

  // Header
  ctx.fillStyle = '#f8fafc';
  ctx.font = `700 24px ${FONT_FAMILY}`;
  ctx.fillText('🗣️ ' + t('cardBrand'), pad, y + 24);

  ctx.fillStyle = '#94a3b8';
  ctx.font = `500 13px ${FONT_FAMILY}`;
  ctx.fillText(t('cardSub'), pad, y + 48);

  // Mode Pill
  const pillText = modes.includes(briefing.detected_mode) ? getSkill(briefing.detected_mode).title : t('legacy');
  ctx.font = `700 13px ${FONT_FAMILY}`;
  const pillW = ctx.measureText(pillText).width + 26;
  drawRoundedRect(ctx, width - pad - pillW, y + 6, pillW, 30, 15);
  ctx.fillStyle = isDating ? 'rgba(251, 113, 133, 0.2)' : 'rgba(56, 189, 248, 0.2)';
  ctx.fill();
  ctx.strokeStyle = isDating ? 'rgba(251, 113, 133, 0.5)' : 'rgba(56, 189, 248, 0.5)';
  ctx.lineWidth = 1;
  ctx.stroke();
  ctx.fillStyle = isDating ? '#fda4af' : '#7dd3fc';
  ctx.fillText(pillText, width - pad - pillW + 13, y + 26);

  y += 72;

  // Section 1: Truth
  ctx.fillStyle = '#94a3b8';
  ctx.font = `700 13px ${FONT_FAMILY}`;
  ctx.fillText('📌 ' + t('literal'), pad, y + 14);
  y += 24;

  drawRoundedRect(ctx, pad, y, contentW, truthBoxH, 14);
  ctx.fillStyle = isDating ? 'rgba(251, 113, 133, 0.14)' : 'rgba(99, 102, 241, 0.16)';
  ctx.fill();
  ctx.strokeStyle = isDating ? 'rgba(251, 113, 133, 0.42)' : 'rgba(99, 102, 241, 0.45)';
  ctx.lineWidth = 1;
  ctx.stroke();

  ctx.fillStyle = '#ffffff';
  ctx.font = `700 22px ${FONT_FAMILY}`;
  truthLines.forEach((line, idx) => {
    ctx.fillText(line, pad + 18, y + 36 + idx * 32);
  });
  y += truthBoxH + 26;

  // Section 2: Core Intent
  ctx.fillStyle = '#94a3b8';
  ctx.font = `700 13px ${FONT_FAMILY}`;
  ctx.fillText('🎯 ' + t('interpret'), pad, y + 14);
  y += 24;

  drawRoundedRect(ctx, pad, y, contentW, intentBoxH, 12);
  ctx.fillStyle = '#161c2a';
  ctx.fill();
  ctx.strokeStyle = 'rgba(148, 163, 184, 0.2)';
  ctx.stroke();

  ctx.fillStyle = '#e2e8f0';
  ctx.font = `400 16px ${FONT_FAMILY}`;
  intentLines.forEach((line, idx) => {
    ctx.fillText(line, pad + 18, y + 30 + idx * 24);
  });
  y += intentBoxH + 26;

  // Section 3: Radar
  ctx.fillStyle = '#94a3b8';
  ctx.font = `700 13px ${FONT_FAMILY}`;
  ctx.fillText('📊 ' + t('radar'), pad, y + 14);
  y += 24;

  const levelColor = { low: '#34d399', medium: '#fbbf24', high: '#f87171' } as const;
  for (const item of briefing.radar) {
    const color = levelColor[item.level];
    ctx.fillStyle = '#f1f5f9';
    ctx.font = `600 15px ${FONT_FAMILY}`;
    ctx.fillText(item.label, pad, y + 16);

    const scoreStr = `${item.score}%`;
    ctx.fillStyle = color;
    ctx.font = `700 15px monospace`;
    const scoreW = ctx.measureText(scoreStr).width;
    ctx.fillText(scoreStr, width - pad - scoreW, y + 16);

    drawRoundedRect(ctx, pad, y + 26, contentW, 10, 5);
    ctx.fillStyle = 'rgba(148, 163, 184, 0.16)';
    ctx.fill();

    const fillW = Math.max(10, Math.round((item.score / 100) * contentW));
    drawRoundedRect(ctx, pad, y + 26, fillW, 10, 5);
    ctx.fillStyle = color;
    ctx.fill();

    y += 56;
  }

  y += 14;

  // Section 4: Suggested Replies
  ctx.fillStyle = '#94a3b8';
  ctx.font = `700 13px ${FONT_FAMILY}`;
  ctx.fillText('💬 ' + t('suggestions'), pad, y + 14);
  y += 24;

  for (const block of replyBlocks) {
    const cardH = 42 + block.lines.length * 22 + 16;
    drawRoundedRect(ctx, pad, y, contentW, cardH, 12);
    ctx.fillStyle = '#161c2a';
    ctx.fill();
    ctx.strokeStyle = 'rgba(148, 163, 184, 0.2)';
    ctx.stroke();

    ctx.fillStyle = isDating ? '#fb7185' : '#38bdf8';
    ctx.font = `700 13px ${FONT_FAMILY}`;
    ctx.fillText(`【${block.style}】`, pad + 16, y + 24);

    ctx.fillStyle = '#f1f5f9';
    ctx.font = `400 15px ${FONT_FAMILY}`;
    block.lines.forEach((line, idx) => {
      ctx.fillText(line, pad + 18, y + 48 + idx * 22);
    });
    y += cardH + 12;
  }

  // Footer
  y += 12;
  ctx.fillStyle = '#64748b';
  ctx.font = `500 12px ${FONT_FAMILY}`;
  ctx.fillText('🔒 ' + t('privacy') + ' · talk-human (MIT)', pad, y + 14);

  const link = document.createElement('a');
  link.download = `talk-human-briefing-${briefing.detected_mode}.png`;
  link.href = canvas.toDataURL('image/png');
  link.click();
}

export function exportComparison(raw: string, neutral: string): void {
  const canvas = document.createElement('canvas');
  const ctx = canvas.getContext('2d')!;
  const font = '30px ' + FONT_FAMILY;
  ctx.font = font;
  const rows = [raw, neutral].map(text => wrapText(ctx, text, 800));
  canvas.width = 920;
  canvas.height = 330 + (rows[0].length + rows[1].length) * 46;
  ctx.fillStyle = '#11171e';
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = '#76e4bd';
  ctx.font = 'bold 32px ' + FONT_FAMILY;
  ctx.fillText(t('comparison'), 60, 78);
  let y = 150;
  rows.forEach((lines, idx) => {
    ctx.fillStyle = idx ? '#76e4bd' : '#a9b5c4';
    ctx.font = '22px ' + FONT_FAMILY;
    ctx.fillText(idx ? t('after') : t('before'), 60, y);
    ctx.fillStyle = '#f5faf9';
    ctx.font = font;
    lines.forEach(line => ctx.fillText(line, 60, y += 46));
    y += 88;
  });
  const link = document.createElement('a');
  link.href = canvas.toDataURL('image/png');
  link.download = 'talk-human.png';
  link.click();
}

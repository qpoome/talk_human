import { t } from './i18n';
import type { AnalysisOutput, MemoryTurn, SpeakerRole } from '../types';

const STORAGE_KEY = 'talk-human:memory:v1';
const MIN_WINDOW = 5;
const MAX_WINDOW = 10;

function makeId(): string {
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`;
}

export class SlidingWindowMemory {
  private turns: MemoryTurn[] = [];
  private windowSize: number;

  constructor(windowSize = 8, private readonly storageKey: string | null = STORAGE_KEY) {
    this.windowSize = this.clampWindowSize(windowSize);
    this.load();
  }

  private clampWindowSize(size: number): number {
    return Math.max(MIN_WINDOW, Math.min(MAX_WINDOW, Math.round(size)));
  }

  getWindowSize(): number {
    return this.windowSize;
  }

  setWindowSize(size: number): void {
    this.windowSize = this.clampWindowSize(size);
  }

  getAllTurns(): MemoryTurn[] {
    return [...this.turns];
  }

  /**
   * Returns only the most recent N turns within the sliding window (5~10 turns)
   * to keep inference fast, private, and free of stale context noise.
   */
  getWindowTurns(): MemoryTurn[] {
    if (this.turns.length <= this.windowSize) {
      return [...this.turns];
    }
    return this.turns.slice(-this.windowSize);
  }

  getTotalCount(): number {
    return this.turns.length;
  }

  addTurn(speaker: SpeakerRole, text: string, analysis?: AnalysisOutput): MemoryTurn {
    const turn: MemoryTurn = {
      id: makeId(),
      speaker,
      text: text.trim(),
      timestamp: Date.now(),
      analysis,
    };
    this.turns.push(turn);
    this.save();
    return turn;
  }

  attachAnalysis(turnId: string, analysis: AnalysisOutput): void {
    const target = this.turns.find((t) => t.id === turnId);
    if (target) {
      target.analysis = analysis;
      this.save();
    }
  }

  removeTurn(turnId: string): void {
    this.turns = this.turns.filter((t) => t.id !== turnId);
    this.save();
  }

  replaceAll(items: Array<{ speaker: SpeakerRole; text: string }>): void {
    const baseTime = Date.now() - items.length * 60_000;
    this.turns = items.map((item, idx) => ({
      id: makeId(),
      speaker: item.speaker,
      text: item.text.trim(),
      timestamp: baseTime + idx * 60_000,
    }));
    this.save();
  }

  clear(): void {
    this.turns = [];
    this.save();
  }

  /**
   * Formats the sliding-window history + the latest message into a structured
   * user prompt block so the model never interprets a line out of context.
   */
  formatContextPrompt(latestMessage: string, excludeTurnId?: string): {
    prompt: string;
    windowTurnsUsed: number;
  } {
    const windowTurns = this.turns.filter((t) => t.id !== excludeTurnId).slice(-this.windowSize);
    const historyLines = windowTurns.map((turn, index) => {
      const label = turn.speaker === 'other' ? t('them') : t('mySide');
      return `${index + 1}. [${label}] ${turn.text}`;
    });

    const historySection =
      historyLines.length > 0
        ? historyLines.join('\n')
        : t('firstMessage');

    const prompt = [
      t('recent', {used: windowTurns.length, max: this.windowSize}),
      historySection,
      '',
      t('latest'),
      latestMessage.trim(),
    ].join('\n');

    return { prompt, windowTurnsUsed: windowTurns.length };
  }

  private save(): void {
    if (!this.storageKey) return;
    try {
      localStorage.setItem(this.storageKey, JSON.stringify(this.turns));
    } catch {
      // Ignore storage quota errors in private browsing
    }
  }

  private load(): void {
    if (!this.storageKey) return;
    try {
      const raw = localStorage.getItem(this.storageKey);
      if (!raw) return;
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        this.turns = parsed.filter(
          (item): item is MemoryTurn =>
            typeof item?.id === 'string' &&
            (item?.speaker === 'other' || item?.speaker === 'me') &&
            typeof item?.text === 'string'
        );
      }
    } catch {
      this.turns = [];
    }
  }
}

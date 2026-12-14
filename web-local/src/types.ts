// Loaded and checked against shared/skills at runtime.
export type ResolvedMode = string;
export type AnalysisMode = 'auto' | ResolvedMode;
export type EngineProvider = 'demo' | 'gemini' | 'groq' | 'webllm';
export type SpeakerRole = 'other' | 'me';
export type RadarLevel = 'low' | 'medium' | 'high';

export interface RadarItem {
  label: string;
  score: number;
  level: RadarLevel;
  note?: string;
}

export interface SuggestedReply {
  style: string;
  text: string;
}

export interface SubtextBriefing {
  detected_mode: ResolvedMode;
  truth: string;
  core_intent: string;
  action_items: string[];
  radar: RadarItem[];
  suggested_replies: SuggestedReply[];
}

export interface RouterResult {
  mode: ResolvedMode;
  confidence: number;
  reason: string;
}

export interface AnalysisOutput {
  briefing: SubtextBriefing;
  router?: RouterResult;
  provider: EngineProvider;
  modelLabel: string;
  latencyMs: number;
  windowTurnsUsed: number;
}

export interface MemoryTurn {
  id: string;
  speaker: SpeakerRole;
  text: string;
  timestamp: number;
  analysis?: AnalysisOutput;
}

export interface EngineConfig {
  provider: EngineProvider;
  geminiApiKey: string;
  geminiModel: string;
  groqApiKey: string;
  groqModel: string;
  webllmModel: string;
  windowSize: number;
}

export interface PresetScenario {
  id: string;
  title: string;
  badge: string;
  modeHint: ResolvedMode;
  history: Array<{ speaker: SpeakerRole; text: string }>;
  latestMessage: string;
  demoBriefing: SubtextBriefing;
  demoRouterReason: string;
}

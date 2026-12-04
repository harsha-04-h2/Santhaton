export type Stance = "supporting" | "contradicting" | "inconclusive";
export type InputMode = "text" | "link" | "file";
export type ProviderMode = "managed" | "local";
export interface Attachment {
  file?: File;
  name: string;
  type: string;
  size: number;
  text?: string;
  dataUrl?: string;
}
export interface InvestigationInput {
  query: string;
  mode: InputMode;
  provider: ProviderMode;
  attachments: Attachment[];
  model?: string;
}
export interface EvidenceSource {
  id: string;
  title: string;
  publisher: string;
  url: string;
  excerpt: string;
  stance: Stance;
  year?: string;
  kind: string;
}
export interface ResearchReport {
  score: number | null;
  verdict: string;
  summary: string;
  extractedText?: string | null;
  transcript?: string | null;
  findings: string[];
  limitations: string;
  model: string;
  nlpClassification?: {
    label: string;
    fakeProbability: number;
    realProbability: number;
    confidence: number;
    inferenceTimeMs: number;
  } | null;
  processingTimeMs?: number;
  usage?: { promptTokens: number; completionTokens: number };
}
export interface InvestigationRecord {
  id: string;
  query: string;
  mode: InputMode;
  provider: ProviderMode;
  createdAt: string;
  sources: EvidenceSource[];
  report: ResearchReport;
  isDemo?: boolean;
}
export type ResearchEvent =
  | { type: "stage"; stage: number; message: string }
  | { type: "source"; source: EvidenceSource }
  | { type: "delta"; text: string }
  | { type: "result"; investigation: InvestigationRecord }
  | { type: "error"; message: string };
export interface ModelInfo {
  id: string;
  name: string;
  provider?: string;
  inputPrice?: number;
  outputPrice?: number;
}
export interface ProviderStatus {
  managed: boolean;
  local: boolean;
  backendReachable?: boolean;
  backendReady?: boolean | null;
  research: string[];
  models: ModelInfo[];
  defaultModel?: string;
}
export interface BenchmarkResult {
  model: string;
  latencyMs: number;
  text: string;
  promptTokens: number;
  completionTokens: number;
  error?: string;
}

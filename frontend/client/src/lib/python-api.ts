import type { InvestigationInput, InvestigationRecord, EvidenceSource, ProviderStatus, ResearchEvent, BenchmarkResult } from '@shared/veritas';

const base = '/api/research';
const historyKey = 'veritas-python-history';
async function request(path: string, init?: RequestInit) {
  const response = await fetch(`${base}${path}`, init);
  if (!response.headers.get('content-type')?.includes('application/json')) throw new Error('The frontend server is not routing requests to VERITAS. Run the server-backed frontend, not a static-only build.');
  const result = await response.json();
  if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : `Backend request failed (${response.status})`);
  return result;
}
export async function getProviders(): Promise<ProviderStatus> {
  const h = await request('/health');
  return { managed: h.llm_provider === 'groq' && h.ready === true, local: h.backend_reachable === true && h.ready !== false, backendReachable: h.backend_reachable === true, backendReady: h.ready, research: h.tavily_configured ? ['Tavily'] : [], models: h.llm_configured ? [{id: h.llm_model, name: h.llm_model, provider: h.llm_provider === 'groq' ? 'Groq' : 'LM Studio (your laptop)'}] : [] };
}
export async function getHistory(offset = 0): Promise<InvestigationRecord[]> {
  return JSON.parse(localStorage.getItem(historyKey) || '[]').slice(offset, offset + 30);
}
export async function deleteHistory(id: string) {
  const records: InvestigationRecord[] = JSON.parse(localStorage.getItem(historyKey) || '[]');
  localStorage.setItem(historyKey, JSON.stringify(records.filter(r => r.id !== id)));
  return {success: true};
}
export async function runBenchmark(_query: string, _models: string[]): Promise<{results: BenchmarkResult[]}> {
  throw new Error('Model benchmarking is not configured for this local backend. No metrics were generated.');
}
export async function investigate(input: InvestigationInput, onEvent: (event: ResearchEvent) => void, signal: AbortSignal) {
  const form = new FormData();
  const attachment = input.attachments[0];
  if (input.mode === 'file' && attachment?.file) {
    form.set('input_type', attachment.type.startsWith('video/') ? 'video' : 'image');
    form.set('file', attachment.file, attachment.name);
  } else if (input.mode === 'link') {
    form.set('input_type', 'url'); form.set('url', input.query);
  } else {
    form.set('input_type', 'text'); form.set('text', input.query);
  }
  onEvent({type: 'stage', stage: 0, message: 'Backend is investigating your claims. Results will appear when evidence analysis completes.'});
  const result = await request('/analyze', {method: 'POST', body: form, signal, headers: {'X-Veritas-Request': '1'}});
  const sources: EvidenceSource[] = result.sources.map((s: any) => {
    const support = result.supporting_evidence.find((e: any) => e.source_id === s.source_id);
    const contradiction = result.contradicting_evidence.find((e: any) => e.source_id === s.source_id);
    return {id: s.source_id, title: s.title, publisher: s.publisher, url: s.url,
      excerpt: support?.verbatim_excerpt || contradiction?.verbatim_excerpt || '',
      stance: support && !contradiction ? 'supporting' : contradiction && !support ? 'contradicting' : 'inconclusive',
      kind: s.authority_tier, year: s.published_date?.slice(0, 4)};
  });
  const nlp = result.nlp_classification;
  const record: InvestigationRecord = {
    id: result.id, query: input.query || attachment?.name || '', mode: input.mode, provider: 'local', createdAt: new Date().toISOString(), sources,
    report: { score: result.credibility_score, verdict: result.verdict, summary: result.summary,
      extractedText: typeof result.extracted_text === 'string' && result.extracted_text ? result.extracted_text : null,
      transcript: typeof result.video_analysis?.transcript === 'string' && result.video_analysis.transcript ? result.video_analysis.transcript : null,
      findings: result.claims.map((c: any) => `${c.verdict}: ${c.claim_text} — ${c.explanation}`),
      limitations: [...result.limitations, 'Evidence score is a heuristic, not a probability.'].join('\n'), model: result.model || 'VERITAS research engine',
      nlpClassification: nlp ? {label: nlp.label, fakeProbability: nlp.fake_probability, realProbability: nlp.real_probability, confidence: nlp.confidence, inferenceTimeMs: nlp.inference_latency_ms} : null,
      processingTimeMs: result.processing_time_ms }
  };
  try {
    const previous = await getHistory();
    localStorage.setItem(historyKey, JSON.stringify([record, ...previous].slice(0, 30)));
  } catch { /* Storage failure must not hide genuine report. */ }
  onEvent({type: 'result', investigation: record});
}

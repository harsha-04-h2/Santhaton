import { useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  ArrowLeft,
  ArrowUpRight,
  Check,
  ChevronRight,
  Download,
  Loader2,
  RotateCcw,
  X,
} from "lucide-react";
import type { EvidenceSource, InvestigationRecord } from "@shared/veritas";
import EvidenceGraph from "./EvidenceGraph";
import { Streamdown } from "streamdown";

export const researchStages = [
  "Understanding the question",
  "Following the sources",
  "Weighing the evidence",
  "Bringing it into focus",
];
export default function ResearchWorkspace({
  query,
  sources,
  record,
  stage,
  stageMessage,
  streamedText,
  loading,
  error,
  onNew,
  onCancel,
  onRetry,
}: {
  query: string;
  sources: EvidenceSource[];
  record: InvestigationRecord | null;
  stage: number;
  stageMessage: string;
  streamedText: string;
  loading: boolean;
  error: string;
  onNew: () => void;
  onCancel: () => void;
  onRetry: () => void;
}) {
  const [tab, setTab] = useState("report");
  const [selected, setSelected] = useState<string>();
  const [filter, setFilter] = useState("all");
  const allSources = record?.sources || sources;
  const report = record?.report;
  const counts = {
    supporting: allSources.filter(s => s.stance === "supporting").length,
    contradicting: allSources.filter(s => s.stance === "contradicting").length,
    inconclusive: allSources.filter(s => s.stance === "inconclusive").length,
  };
  const filtered = allSources.filter(
    s => filter === "all" || s.stance === filter
  );
  function download() {
    if (!record) return;
    const extractedSection = report?.transcript ? `\n\n## Audio transcript (ElevenLabs Scribe)\n${report.transcript}` : report?.extractedText ? `\n\n## Extracted text (OCR.space)\n${report.extractedText}` : "";
    const text = `# ${record.query}\n\n${record.isDemo ? "CURATED EXAMPLE — Score is illustrative.\n\n" : ""}${report?.verdict}\n\n${report?.summary}${extractedSection}\n\n## Findings\n${report?.findings.map(f => `- ${f}`).join("\n")}\n\n## Sources\n${allSources.map(s => `- [${s.title}](${s.url}) — ${s.stance}\n  ${s.excerpt}`).join("\n")}\n\n## Limitations\n${report?.limitations}\n\nModel: ${report?.model}\n`;
    const url = URL.createObjectURL(
      new Blob([text], { type: "text/markdown" })
    );
    const a = document.createElement("a");
    a.href = url;
    a.download = "veritas-investigation.md";
    a.click();
    URL.revokeObjectURL(url);
  }
  return (
    <motion.main
      className="workspace page-shell"
      initial={{ opacity: 0, y: 15 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.6 }}
    >
      <div className="workspace-topline">
        <button className="text-button" onClick={onNew}>
          <ArrowLeft size={15} />
          New investigation
        </button>
        <span className="eyebrow">
          {record?.isDemo
            ? "CURATED EXAMPLE · NOT A LIVE RESULT"
            : loading
              ? "AN INVESTIGATION IN MOTION"
              : "YOUR CREDIBILITY REPORT"}
        </span>
        {record && (
          <button className="text-button" onClick={download}>
            Export
            <Download size={14} />
          </button>
        )}
      </div>
      <div className="investigation-title">
        <p className="eyebrow">THE QUESTION</p>
        <h1>{query}</h1>
        <p>
          {loading
            ? "A little patience. A clearer perspective."
            : record?.isDemo
              ? "Explore how a question becomes a considered answer."
              : `${allSources.length} sources connected · ${new Date(record?.createdAt || Date.now()).toLocaleDateString(undefined, { month: "long", day: "numeric" })}`}
        </p>
      </div>
      {loading && (
        <div className="research-progress" aria-live="polite">
          <div className="stage-list">
            {researchStages.map((title, i) => (
              <div
                key={title}
                className={`research-stage ${stage === i ? "current" : ""} ${stage > i ? "done" : ""}`}
              >
                <span>
                  {stage > i ? (
                    <Check size={13} />
                  ) : stage === i ? (
                    <Loader2 size={13} className="spin" />
                  ) : (
                    String(i + 1).padStart(2, "0")
                  )}
                </span>
                <p>{title}</p>
              </div>
            ))}
          </div>
          <div className="stage-note">
            <span>{stageMessage || researchStages[stage]}</span>
            <button onClick={onCancel}>
              Stop investigation <X size={12} />
            </button>
          </div>
        </div>
      )}
      {error && (
        <div className="research-error" role="alert">
          <div>
            <h3>Let’s try that again.</h3>
            <p>{error}</p>
          </div>
          <button className="outline-button" onClick={onRetry}>
            <RotateCcw size={14} />
            Retry investigation
          </button>
        </div>
      )}
      {record && (
        <nav className="report-tabs" aria-label="Investigation views">
          {[
            { id: "report", name: "The overview" },
            { id: "map", name: "Evidence map" },
            { id: "sources", name: `Sources (${allSources.length})` },
          ].map(item => (
            <button
              key={item.id}
              className={tab === item.id ? "active" : ""}
              onClick={() => setTab(item.id)}
            >
              {item.name}
              {tab === item.id && <motion.span layoutId="report-tab" />}
            </button>
          ))}
          <span>Evidence, before opinion.</span>
        </nav>
      )}
      <AnimatePresence mode="wait">
        <motion.div
          key={tab + Boolean(record)}
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.25 }}
        >
          {record && tab === "report" && (
            <>
              <section className="report-overview">
                <div className="score-section">
                  <div className="score-ring">
                    <svg viewBox="0 0 200 200" aria-hidden="true">
                      <circle
                        cx="100"
                        cy="100"
                        r="90"
                        fill="none"
                        stroke="#e9ede8"
                        strokeWidth="1.5"
                      />
                      <motion.circle
                        initial={{ pathLength: 0 }}
                        animate={{ pathLength: (report?.score || 0) / 100 }}
                        transition={{ duration: 1.3, ease: "easeOut" }}
                        cx="100"
                        cy="100"
                        r="90"
                        fill="none"
                        stroke="#819f8c"
                        strokeWidth="2.5"
                        strokeLinecap="round"
                        transform="rotate(-90 100 100)"
                      />
                      {Array.from({ length: 50 }, (_, i) => (
                        <line
                          key={i}
                          x1="100"
                          y1="15"
                          x2="100"
                          y2="19"
                          transform={`rotate(${i * 7.2} 100 100)`}
                          stroke="#cdd7ce"
                          strokeWidth="0.5"
                        />
                      ))}
                    </svg>
                    <div>
                      <strong>{report?.score ?? "—"}</strong>
                      {report?.score !== null && <span>/ 100</span>}
                    </div>
                  </div>
                  <p>
                    {record.isDemo
                      ? "Illustrative confidence"
                      : "AI evidence assessment"}
                  </p>
                  <small>Not a probability of truth</small>
                </div>
                <div className="report-summary">
                  <span className="eyebrow">THE SIGNAL</span>
                  <h2>{report?.verdict}</h2>
                  <p>{report?.summary}</p>
                  <div
                    className="evidence-balance"
                    aria-label="Evidence distribution"
                  >
                    {Object.entries(counts).map(
                      ([stance, count]) =>
                        count > 0 && (
                          <div
                            key={stance}
                            className={stance}
                            style={{ flex: count }}
                            title={`${count} ${stance}`}
                          />
                        )
                    )}
                  </div>
                  <div className="balance-labels">
                    {Object.entries(counts).map(([stance, count]) => (
                      <span key={stance}>
                        <i className={stance} />
                        {count} {stance}
                      </span>
                    ))}
                  </div>
                </div>
              </section>
              {!record.isDemo && (report?.transcript || report?.extractedText) && (
                <section className="key-findings">
                  <div className="section-heading">
                    <span className="eyebrow">{report?.transcript ? "AUDIO TRANSCRIPT · ELEVENLABS SCRIBE" : "EXTRACTED TEXT · OCR.SPACE"}</span>
                    <h2>{report?.transcript ? "What the audio actually says." : "What your upload actually says."}</h2>
                  </div>
                  <p style={{whiteSpace: "pre-wrap"}}>{report?.transcript || report?.extractedText}</p>
                  <small>This is the exact content passed to the classifier and the research engine — no summaries, no substitutions.</small>
                </section>
              )}
              {!record.isDemo && (
                <section className="key-findings">
                  <div className="section-heading">
                    <span className="eyebrow">LINGUISTIC ANALYSIS · DISTILBERT</span>
                    <h2>{report?.nlpClassification?.label || "Classifier unavailable"}</h2>
                  </div>
                  {report?.nlpClassification && (
                    <>
                      <div className="evidence-balance" aria-label="Classifier probability distribution">
                        <div className="contradicting" style={{flex: report.nlpClassification.fakeProbability}} />
                        <div className="supporting" style={{flex: report.nlpClassification.realProbability}} />
                      </div>
                      <div className="balance-labels">
                        <span><i className="contradicting" />FAKE {(report.nlpClassification.fakeProbability * 100).toFixed(1)}%</span>
                        <span><i className="supporting" />REAL {(report.nlpClassification.realProbability * 100).toFixed(1)}%</span>
                        <span>Confidence {(report.nlpClassification.confidence * 100).toFixed(1)}%</span>
                        <span>{report.nlpClassification.inferenceTimeMs.toFixed(0)} ms inference</span>
                      </div>
                    </>
                  )}
                  <p>Trained linguistic classifier output, not factual proof. The credibility report above is calculated separately from external evidence.</p>
                  {report?.processingTimeMs !== undefined && <small>Total investigation: {(report.processingTimeMs / 1000).toFixed(1)} seconds</small>}
                </section>
              )}
              <section className="key-findings">
                <div className="section-heading">
                  <span className="eyebrow">A CLOSER LOOK</span>
                  <h2>What the evidence tells us.</h2>
                </div>
                <div className="findings-list">
                  {report?.findings.map((finding, i) => (
                    <div key={finding}>
                      <span className="finding-number">
                        {String(i + 1).padStart(2, "0")}
                      </span>
                      <p>
                        {finding
                          .split(/(\[[^\]]+\])/g)
                          .map((part, partIndex) => {
                            const id = part.match(/^\[([^\]]+)\]$/)?.[1];
                            const sourceIndex = allSources.findIndex(
                              source => source.id === id
                            );
                            return sourceIndex >= 0 ? (
                              <button
                                key={partIndex}
                                className="inline-citation"
                                aria-label={`View source ${sourceIndex + 1}: ${allSources[sourceIndex].title}`}
                                onClick={() => {
                                  setSelected(allSources[sourceIndex].id);
                                  setTab("map");
                                }}
                              >
                                [{sourceIndex + 1}]
                              </button>
                            ) : (
                              part
                            );
                          })}
                      </p>
                    </div>
                  ))}
                </div>
              </section>
              <div className="section-line-heading">
                <h2>Follow the evidence.</h2>
                <button className="text-button" onClick={() => setTab("map")}>
                  Explore connections
                  <ArrowUpRight size={16} />
                </button>
              </div>
              <div className="source-list">
                {allSources.slice(0, 3).map((source, i) => (
                  <SourceCard
                    key={source.id}
                    source={source}
                    index={i}
                    onSelect={() => {
                      setSelected(source.id);
                      setTab("map");
                    }}
                  />
                ))}
              </div>
              <aside className="limitations">
                <span className="eyebrow">ROOM FOR UNCERTAINTY</span>
                <p>{report?.limitations}</p>
                <small>
                  {report?.model} ·{" "}
                  {record.isDemo
                    ? "Prebuilt example, no AI call made"
                    : "AI-assisted synthesis. Always read the original sources."}
                </small>
              </aside>
            </>
          )}
          {record && tab === "map" && (
            <EvidenceGraph
              sources={allSources}
              selected={selected}
              onSelect={setSelected}
            />
          )}
          {(tab === "sources" || !record) && (
            <section className="sources-workspace">
              <div className="section-line-heading">
                <h2>
                  {loading
                    ? "The picture is taking shape."
                    : error
                      ? "Evidence discovered so far."
                      : "Go straight to the source."}
                </h2>
                <span className="eyebrow">{allSources.length} SOURCES</span>
              </div>
              {record && (
                <div className="source-filters">
                  {["all", "supporting", "contradicting", "inconclusive"].map(
                    value => (
                      <button
                        className={filter === value ? "active" : ""}
                        key={value}
                        onClick={() => setFilter(value)}
                      >
                        {value === "all" ? "All evidence" : value}
                      </button>
                    )
                  )}
                </div>
              )}
              <div className="source-list">
                {filtered.map((source, i) => (
                  <SourceCard
                    key={source.id}
                    source={source}
                    index={i}
                    onSelect={
                      record
                        ? () => {
                            setSelected(source.id);
                            setTab("map");
                          }
                        : undefined
                    }
                  />
                ))}
              </div>
              {!allSources.length && !error && (
                <div className="source-placeholder">
                  <div className="source-line" />
                  <div className="source-line short" />
                  <p>Looking for the evidence beneath the headline.</p>
                </div>
              )}
              {record && !filtered.length && (
                <p className="empty-filter">
                  No sources in this category. Absence of a contradiction is not
                  proof of a claim.
                </p>
              )}
              {loading && streamedText && (
                <div className="streaming-notes">
                  <span className="eyebrow">SYNTHESIS IN PROGRESS</span>
                  <Streamdown>{streamedText}</Streamdown>
                </div>
              )}
            </section>
          )}
        </motion.div>
      </AnimatePresence>
      {record && (
        <div className="report-bottom">
          <span>Stay curious. Believe responsibly.</span>
          <button className="text-button" onClick={onNew}>
            Ask another question
            <ChevronRight size={15} />
          </button>
        </div>
      )}
    </motion.main>
  );
}
function SourceCard({
  source,
  index,
  onSelect,
}: {
  source: EvidenceSource;
  index: number;
  onSelect?: () => void;
}) {
  return (
    <motion.article
      className="source-card"
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: Math.min(index * 0.06, 0.3), duration: 0.35 }}
    >
      <div className="source-index">{String(index + 1).padStart(2, "0")}</div>
      <div className="source-content">
        <div className="source-meta">
          <span>{source.publisher}</span>
          <span>
            {source.year || "Source"}
            <span className="meta-dot">·</span>
            {source.kind}
          </span>
        </div>
        <a
          href={source.url}
          target="_blank"
          rel="noreferrer"
          className="source-title"
        >
          {source.title}
          <ArrowUpRight size={15} />
        </a>
        <p>{source.excerpt}</p>
        <div className="source-bottom">
          <span className={`stance ${source.stance}`}>
            <i />
            {source.stance}
          </span>
          {onSelect && (
            <button onClick={onSelect}>
              View connection
              <ChevronRight size={12} />
            </button>
          )}
        </div>
      </div>
    </motion.article>
  );
}

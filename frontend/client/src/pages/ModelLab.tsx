import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { motion } from "framer-motion";
import {
  ArrowUpRight,
  Check,
  ChevronRight,
  Loader2,
  Plus,
  X,
  Timer,
  ArrowRight,
} from "lucide-react";
import { Streamdown } from "streamdown";
import type { BenchmarkResult } from "@shared/veritas";
import { getProviders, runBenchmark } from "@/lib/python-api";
import { Footer, ProviderDialog } from "@/components/VeritasShell";
import { useDialog } from "@/lib/use-dialog";

export default function ModelLab() {
  const {
    data: providers,
    error: providerError,
    refetch,
  } = useQuery({
    queryKey: ["providers"],
    queryFn: getProviders,
    staleTime: 60000,
    retry: 1,
  });
  const [selected, setSelected] = useState<string[]>([]);
  const [query, setQuery] = useState(
    "What evidence would you look for before accepting a scientific claim?"
  );
  const [confirm, setConfirm] = useState(false);
  const [running, setRunning] = useState(false);
  const [results, setResults] = useState<BenchmarkResult[]>([]);
  const [error, setError] = useState("");
  const [settings, setSettings] = useState(false);
  useDialog(confirm, () => setConfirm(false));
  const models = providers?.models || [];
  function toggle(id: string) {
    setError("");
    setSelected(all =>
      all.includes(id)
        ? all.filter(item => item !== id)
        : all.length < 3
          ? [...all, id]
          : all
    );
  }
  async function run() {
    setConfirm(false);
    setRunning(true);
    setError("");
    setResults([]);
    try {
      const response = await runBenchmark(query.trim(), selected);
      setResults(response.results);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setRunning(false);
    }
  }
  return (
    <>
      <motion.main
        className="page-shell secondary-page model-page"
        initial={{ opacity: 0, y: 15 }}
        animate={{ opacity: 1, y: 0 }}
      >
        <div className="page-heading">
          <span className="eyebrow">THE INTELLIGENCE, EXAMINED</span>
          <h1>
            Different minds.
            <br />
            <span>The same question.</span>
          </h1>
          <p>
            Compare how available models reason, respond, and use their time.
            <br />
            No leaderboards. Just a little more transparency.
          </p>
        </div>
        <section className="model-experiment">
          <div className="section-line-heading">
            <h2>VERITAS DistilBERT</h2>
            <span className="eyebrow">REPOSITORY-REPORTED EVALUATION</span>
          </div>
          <p>Fine-tuned on the ISOT Fake and Real News dataset. The model repository reports 99.67% test accuracy and 99.67% macro F1 on a 1,200-example test split; these metrics have not been independently reproduced here.</p>
          <p>5,600 training examples · 1,200 validation examples · 1 training epoch · 256-token maximum input.</p>
          <a href="https://github.com/chiranth2066-cmyk/veritas-ml" target="_blank" rel="noreferrer">View model repository</a>
        </section>
        <section className="model-experiment">
          <div className="section-line-heading">
            <h2>Set up a comparison.</h2>
            <span className="eyebrow">UP TO 3 MODELS</span>
          </div>
          <div className="model-selection">
            {models.length ? (
              models.map(model => (
                <button
                  disabled={
                    running ||
                    (!selected.includes(model.id) && selected.length >= 3)
                  }
                  className={`model-option ${selected.includes(model.id) ? "selected" : ""}`}
                  key={model.id}
                  onClick={() => toggle(model.id)}
                >
                  <span className="model-checkbox">
                    {selected.includes(model.id) ? (
                      <Check size={12} />
                    ) : (
                      <Plus size={12} />
                    )}
                  </span>
                  <span>
                    {model.name || model.id}
                    <small>{model.provider || model.id}</small>
                  </span>
                </button>
              ))
            ) : (
              <p className="catalog-message">
                {providerError
                  ? "The model catalog is not available right now."
                  : "Finding the available minds…"}
                {providerError && (
                  <button className="text-button" onClick={() => refetch()}>
                    Try again
                    <ArrowRight size={14} />
                  </button>
                )}
              </p>
            )}
          </div>
          <label className="benchmark-label" htmlFor="benchmark-question">
            One question, multiple perspectives.
          </label>
          <textarea
            id="benchmark-question"
            maxLength={2000}
            value={query}
            disabled={running}
            onChange={event => setQuery(event.target.value)}
            placeholder="Give every model the same question…"
          />
          <div className="benchmark-controls">
            <p>
              {selected.length} model{selected.length !== 1 ? "s" : ""} selected
              <span>·</span>Real responses. Measured latency.
            </p>
            <button
              className="dark-button"
              disabled={running || selected.length === 0 || !query.trim()}
              onClick={() => setConfirm(true)}
            >
              {running ? (
                <>
                  <Loader2 size={15} className="spin" />
                  Comparing perspectives…
                </>
              ) : (
                <>
                  Compare models
                  <ArrowUpRight size={15} />
                </>
              )}
            </button>
          </div>
          {error && (
            <p className="composer-error" role="alert">
              {error}
            </p>
          )}
        </section>
        {running && (
          <div className="benchmark-loading">
            <Loader2 size={21} className="spin" />
            <h3>A fair question takes a moment.</h3>
            <p>
              Each selected model is responding independently. Results appear
              when the comparison finishes.
            </p>
          </div>
        )}
        {results.length > 0 && (
          <section className="benchmark-results">
            <div className="section-line-heading">
              <h2>The responses, side by side.</h2>
              <span className="eyebrow">LIVE MODEL OUTPUT</span>
            </div>
            <div className={`benchmark-columns count-${results.length}`}>
              {results.map(result => (
                <article key={result.model}>
                  <div className="benchmark-result-heading">
                    <span className="eyebrow">
                      {models.find(m => m.id === result.model)?.name ||
                        result.model}
                    </span>
                    <div>
                      <Timer size={12} />
                      {(result.latencyMs / 1000).toFixed(2)}s
                    </div>
                  </div>
                  {result.error ? (
                    <p className="composer-error">{result.error}</p>
                  ) : (
                    <Streamdown>{result.text}</Streamdown>
                  )}
                  <div className="benchmark-usage">
                    <span>
                      {result.promptTokens.toLocaleString()} input tokens
                    </span>
                    <span>
                      {result.completionTokens.toLocaleString()} output tokens
                    </span>
                  </div>
                </article>
              ))}
            </div>
            <p className="model-disclaimer">
              One prompt is not a comprehensive evaluation. Latency varies with
              load; fluent output is not evidence of factual accuracy. This
              comparison does not use live source retrieval.
            </p>
          </section>
        )}
        {!results.length && !running && (
          <div className="lab-note">
            <span>01</span>
            <div>
              <h3>Capability isn’t a single number.</h3>
              <p>
                A quick answer and a thoughtful answer aren’t always the same
                thing. Look at the reasoning, check the claims, and choose what
                fits your question.
              </p>
            </div>
            <ChevronRight size={20} />
          </div>
        )}
      </motion.main>
      <Footer onSettings={() => setSettings(true)} />
      <ProviderDialog
        open={settings}
        onClose={() => setSettings(false)}
        providers={providers}
      />
      {confirm && (
        <div className="dialog-backdrop" onClick={() => setConfirm(false)}>
          <section
            className="confirm-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="benchmark-confirm-title"
            onClick={event => event.stopPropagation()}
          >
            <button
              className="dialog-close"
              aria-label="Cancel comparison"
              onClick={() => setConfirm(false)}
            >
              <X size={18} />
            </button>
            <span className="eyebrow">A LITTLE TRANSPARENCY</span>
            <h2 id="benchmark-confirm-title">Run this live comparison?</h2>
            <p>
              This sends your question to {selected.length} selected model
              {selected.length !== 1 ? "s" : ""}. It makes at most{" "}
              <strong>
                {selected.length} paid AI call{selected.length !== 1 ? "s" : ""}
              </strong>
              , with no automatic retries.
            </p>
            <p>
              Usage is charged to the project owner’s monthly AI allowance, then
              their paid Webdev balance. The current catalog does not provide
              reliable pricing, so a monetary estimate is unavailable. No calls
              have been made yet.
            </p>
            <div>
              <button
                className="outline-button"
                onClick={() => setConfirm(false)}
              >
                Not now
              </button>
              <button className="dark-button" onClick={run}>
                Approve {selected.length} calls
                <ArrowUpRight size={14} />
              </button>
            </div>
          </section>
        </div>
      )}
    </>
  );
}

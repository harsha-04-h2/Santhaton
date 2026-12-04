import {
  lazy,
  Suspense,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import { motion, AnimatePresence } from "framer-motion";
import { ArrowDown, ArrowUpRight, ArrowRight } from "lucide-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type {
  EvidenceSource,
  InvestigationInput,
  InvestigationRecord,
} from "@shared/veritas";
import { getProviders, investigate } from "@/lib/python-api";
import { sampleInvestigation } from "@/lib/sample-investigation";
import SilkField from "@/components/SilkField";
import InvestigationComposer from "@/components/InvestigationComposer";
import { Footer, ProviderDialog } from "@/components/VeritasShell";

const ResearchWorkspace = lazy(() => import("@/components/ResearchWorkspace"));

export default function Home() {
  const [query, setQuery] = useState("");
  const [workspace, setWorkspace] = useState(false);
  const [record, setRecord] = useState<InvestigationRecord | null>(null);
  const [sources, setSources] = useState<EvidenceSource[]>([]);
  const [stage, setStage] = useState(0);
  const [stageMessage, setStageMessage] = useState("");
  const [streamedText, setStreamedText] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [settings, setSettings] = useState(false);
  const controller = useRef<AbortController | null>(null);
  const inputRef = useRef<InvestigationInput | null>(null);
  const queryClient = useQueryClient();
  const { data: providers } = useQuery({
    queryKey: ["providers"],
    queryFn: getProviders,
    staleTime: 60000,
    retry: 1,
  });

  const reset = useCallback(() => {
    controller.current?.abort();
    inputRef.current = null;
    sessionStorage.removeItem("veritas-active-record");
    window.dispatchEvent(
      new CustomEvent<string>("veritas:active-record", { detail: "" })
    );
    setWorkspace(false);
    setLoading(false);
    setRecord(null);
    setError("");
    setSources([]);
    setQuery("");
    setStreamedText("");
    window.scrollTo({ top: 0, behavior: "smooth" });
  }, []);

  const openRecord = useCallback((saved: InvestigationRecord) => {
    controller.current?.abort();
    inputRef.current = null;
    sessionStorage.setItem("veritas-active-record", saved.id);
    window.dispatchEvent(
      new CustomEvent<string>("veritas:active-record", { detail: saved.id })
    );
    setQuery(saved.query);
    setRecord(saved);
    setSources(saved.sources);
    setWorkspace(true);
    setLoading(false);
    setError("");
    setStreamedText("");
    window.scrollTo({ top: 0, behavior: "smooth" });
  }, []);

  useEffect(() => {
    const restored = sessionStorage.getItem("veritas-open-record");
    if (restored) {
      sessionStorage.removeItem("veritas-open-record");
      try {
        openRecord(JSON.parse(restored) as InvestigationRecord);
      } catch {
        /* Ignore stale navigation state. */
      }
    }
    const onNewChat = () => reset();
    const onOpenRecord = (event: Event) =>
      openRecord((event as CustomEvent<InvestigationRecord>).detail);
    window.addEventListener("veritas:new-chat", onNewChat);
    window.addEventListener("veritas:open-record", onOpenRecord);
    return () => {
      controller.current?.abort();
      window.removeEventListener("veritas:new-chat", onNewChat);
      window.removeEventListener("veritas:open-record", onOpenRecord);
    };
  }, [openRecord, reset]);
  async function start(input: InvestigationInput) {
    controller.current?.abort();
    sessionStorage.removeItem("veritas-active-record");
    window.dispatchEvent(
      new CustomEvent<string>("veritas:active-record", { detail: "" })
    );
    const abort = new AbortController();
    controller.current = abort;
    inputRef.current = input;
    setQuery(input.query);
    setWorkspace(true);
    setLoading(true);
    setSources([]);
    setRecord(null);
    setStage(0);
    setStageMessage("Defining what needs to be verified.");
    setError("");
    setStreamedText("");
    window.scrollTo({ top: 0, behavior: "smooth" });
    try {
      await investigate(
        input,
        event => {
          if (abort.signal.aborted) return;
          if (event.type === "stage") {
            setStage(event.stage);
            setStageMessage(event.message);
          } else if (event.type === "source")
            setSources(previous => {
              const next = previous.filter(
                source => source.id !== event.source.id
              );
              return [...next, event.source];
            });
          else if (event.type === "delta")
            setStreamedText(previous => previous + event.text);
          else if (event.type === "result") {
            setRecord(event.investigation);
            setSources(event.investigation.sources);
            sessionStorage.setItem(
              "veritas-active-record",
              event.investigation.id
            );
            window.dispatchEvent(
              new CustomEvent<string>("veritas:active-record", {
                detail: event.investigation.id,
              })
            );
            void queryClient.invalidateQueries({
              queryKey: ["sidebar-history"],
            });
            void queryClient.invalidateQueries({ queryKey: ["history"] });
          }
        },
        abort.signal
      );
    } catch (e) {
      if (!abort.signal.aborted) setError((e as Error).message);
    } finally {
      if (!abort.signal.aborted) setLoading(false);
    }
  }
  function sample() {
    controller.current?.abort();
    sessionStorage.removeItem("veritas-active-record");
    window.dispatchEvent(
      new CustomEvent<string>("veritas:active-record", { detail: "" })
    );
    setRecord(sampleInvestigation);
    setQuery(sampleInvestigation.query);
    setWorkspace(true);
    setLoading(false);
    setError("");
    window.scrollTo({ top: 0, behavior: "smooth" });
  }
  function cancel() {
    controller.current?.abort();
    setLoading(false);
    setError(
      "Investigation paused. You can retry your question, or start a new one."
    );
  }
  function chooseSuggestion(value: string) {
    setQuery(value);
    document.querySelector<HTMLTextAreaElement>(".composer textarea")?.focus();
  }
  const reveal = {
    initial: { y: "110%" },
    animate: { y: 0 },
    transition: {
      duration: 0.9,
      ease: [0.22, 1, 0.36, 1] as [number, number, number, number],
    },
  };
  return (
    <>
      <div className={workspace ? "workspace-silk" : "hero-silk"}>
        <SilkField organized={workspace} />
      </div>
      <AnimatePresence mode="wait">
        {!workspace ? (
          <motion.main
            key="home"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0, y: -20 }}
            transition={{ duration: 0.35 }}
          >
            <section className="hero">
              <div className="hero-content">
                <motion.p
                  className="hero-eyebrow"
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  transition={{ delay: 0.15, duration: 0.8 }}
                >
                  INDEPENDENT THINKING, INTELLIGENTLY ASSISTED
                </motion.p>
                <div className="headline-mask">
                  <motion.h1 {...reveal}>
                    Clarity in the noise<span>.</span>
                  </motion.h1>
                </div>
                <motion.p
                  className="hero-description"
                  initial={{ opacity: 0, y: 12 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: 0.3, duration: 0.8 }}
                >
                  An intelligent way to question what you read.
                  <br />
                  <span>Research deeply. Believe responsibly.</span>
                </motion.p>
                <motion.div
                  className="hero-composer"
                  initial={{ opacity: 0, y: 24 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ delay: 0.45, duration: 0.8 }}
                >
                  <InvestigationComposer
                    query={query}
                    setQuery={setQuery}
                    onSubmit={start}
                    providers={providers}
                    onSettings={() => setSettings(true)}
                  />
                </motion.div>
                <motion.div
                  className="suggestions"
                  initial={{ opacity: 0 }}
                  animate={{ opacity: 1 }}
                  transition={{ delay: 0.75, duration: 0.9 }}
                >
                  <span>A little curiosity goes a long way.</span>
                  <div>
                    <button
                      onClick={() =>
                        chooseSuggestion("Does coffee actually help you focus?")
                      }
                    >
                      Coffee & cognition
                      <ArrowUpRight size={12} />
                    </button>
                    <button
                      onClick={() =>
                        chooseSuggestion(
                          "What does research say about a four-day workweek?"
                        )
                      }
                    >
                      The four-day workweek
                      <ArrowUpRight size={12} />
                    </button>
                    <button
                      onClick={() =>
                        chooseSuggestion(
                          "Are electric cars better for the environment over their full lifetime?"
                        )
                      }
                    >
                      Beyond the EV headlines
                      <ArrowUpRight size={12} />
                    </button>
                  </div>
                </motion.div>
              </div>
              <div className="hero-bottom">
                <span>LESS CERTAINTY. MORE UNDERSTANDING.</span>
                <a href="#perspective" aria-label="Discover our approach">
                  <ArrowDown size={14} />
                </a>
                <span>DESIGNED FOR THE CURIOUS.</span>
              </div>
            </section>
            <section
              className="perspective-section page-shell"
              id="perspective"
            >
              <div className="perspective-intro">
                <span className="eyebrow">THINKING, WITH DEPTH</span>
                <h2>
                  Not just an answer.
                  <br />
                  <span>A clearer perspective.</span>
                </h2>
                <p>
                  Headlines travel fast. Understanding takes a little more.
                  VERITAS follows the evidence, surfaces the nuance, and gives
                  you room to make up your own mind.
                </p>
                <button className="text-button" onClick={sample}>
                  See an example investigation
                  <ArrowUpRight size={16} />
                </button>
              </div>
              <div className="approach-steps">
                {[
                  {
                    n: "01",
                    title: "Begin with a question.",
                    text: "A claim, an article, a document. Bring whatever makes you pause.",
                  },
                  {
                    n: "02",
                    title: "Follow the evidence.",
                    text: "Trace the sources. See what supports a claim, what challenges it, and what’s still unclear.",
                  },
                  {
                    n: "03",
                    title: "See the whole picture.",
                    text: "A considered report, connected evidence, and the context to think for yourself.",
                  },
                ].map(item => (
                  <div key={item.n}>
                    <span>{item.n}</span>
                    <div>
                      <h3>{item.title}</h3>
                      <p>{item.text}</p>
                    </div>
                  </div>
                ))}
              </div>
            </section>
            <section className="example-section page-shell">
              <div>
                <span className="eyebrow">A QUESTION WORTH ASKING</span>
                <h2>
                  Does coffee actually
                  <br />
                  help you focus?
                </h2>
                <p>A familiar ritual. A more nuanced story.</p>
              </div>
              <div className="example-detail">
                <div className="example-mini-network" aria-hidden="true">
                  <svg viewBox="0 0 230 120">
                    <path
                      d="M30 85C80 85 85 35 126 35S167 65 205 25M30 85Q110 120 184 93M126 35L184 93"
                      stroke="#becdc2"
                      strokeWidth="1"
                      fill="none"
                    />
                    <circle cx="30" cy="85" r="5" fill="#e5d7ca" />
                    <circle cx="126" cy="35" r="8" fill="#a9bfb0" />
                    <circle cx="205" cy="25" r="4" fill="#c7c4dc" />
                    <circle cx="184" cy="93" r="5" fill="#d0d8c8" />
                  </svg>
                </div>
                <p>
                  Explore a curated report with connected sources and room for
                  uncertainty.
                </p>
                <button className="text-button" onClick={sample}>
                  Follow this investigation
                  <ArrowRight size={16} />
                </button>
                <small>Prebuilt example · no AI call or charge</small>
              </div>
            </section>
          </motion.main>
        ) : (
          <Suspense
            key="workspace"
            fallback={
              <div className="empty-state">
                <p>Bringing your workspace into focus…</p>
              </div>
            }
          >
            <ResearchWorkspace
              query={query}
              sources={sources}
              record={record}
              stage={stage}
              stageMessage={stageMessage}
              streamedText={streamedText}
              loading={loading}
              error={error}
              onNew={reset}
              onCancel={cancel}
              onRetry={() => inputRef.current && void start(inputRef.current)}
            />
          </Suspense>
        )}
      </AnimatePresence>
      <Footer onSettings={() => setSettings(true)} />
      <ProviderDialog
        open={settings}
        onClose={() => setSettings(false)}
        providers={providers}
      />
    </>
  );
}

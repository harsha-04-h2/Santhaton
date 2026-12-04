import { useState } from "react";
import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { Link, useLocation } from "wouter";
import { motion } from "framer-motion";
import {
  ArrowUpRight,
  Search,
  Trash2,
  Loader2,
  ArrowRight,
  RotateCcw,
  X,
} from "lucide-react";
import type { InvestigationRecord } from "@shared/veritas";
import { deleteHistory, getHistory, getProviders } from "@/lib/python-api";
import { Footer, ProviderDialog } from "@/components/VeritasShell";
import { useDialog } from "@/lib/use-dialog";

export default function History() {
  const [search, setSearch] = useState("");
  const [settings, setSettings] = useState(false);
  const [deleting, setDeleting] = useState<string>();
  const [confirm, setConfirm] = useState<InvestigationRecord>();
  const [error, setError] = useState("");
  useDialog(Boolean(confirm), () => {
    if (!deleting) setConfirm(undefined);
  });
  const [, navigate] = useLocation();
  const client = useQueryClient();
  const history = useInfiniteQuery({
    queryKey: ["history"],
    queryFn: ({ pageParam }) => getHistory(pageParam),
    initialPageParam: 0,
    getNextPageParam: (lastPage, _pages, lastOffset) =>
      lastPage.length === 40 ? lastOffset + 40 : undefined,
    retry: 1,
  });
  const { data: providers } = useQuery({
    queryKey: ["providers"],
    queryFn: getProviders,
    staleTime: 60000,
  });
  const loadedRecords = history.data?.pages.flat() || [];
  const records = loadedRecords.filter(record =>
    record.query.toLowerCase().includes(search.toLowerCase())
  );
  function open(record: InvestigationRecord) {
    sessionStorage.setItem("veritas-open-record", JSON.stringify(record));
    navigate("/");
  }
  async function remove() {
    if (!confirm) return;
    setDeleting(confirm.id);
    setError("");
    try {
      await deleteHistory(confirm.id);
      if (sessionStorage.getItem("veritas-active-record") === confirm.id) {
        sessionStorage.removeItem("veritas-active-record");
      }
      setConfirm(undefined);
      await client.invalidateQueries({ queryKey: ["history"] });
      await client.invalidateQueries({ queryKey: ["sidebar-history"] });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setDeleting(undefined);
    }
  }
  return (
    <>
      <motion.main
        className="page-shell secondary-page history-page"
        initial={{ opacity: 0, y: 15 }}
        animate={{ opacity: 1, y: 0 }}
      >
        <div className="page-heading">
          <span className="eyebrow">A TRAIL OF CURIOSITY</span>
          <h1>
            Questions worth
            <br />
            <span>coming back to.</span>
          </h1>
          <p>
            Your investigations, their evidence, and the thinking along the way.
          </p>
        </div>
        <div className="history-toolbar">
          <span>
            {loadedRecords.length}{" "}
            {history.hasNextPage ? "investigations loaded" : "investigations"}
          </span>
          <label>
            <Search size={15} />
            <input
              aria-label="Search loaded investigation history"
              placeholder="Find a question…"
              value={search}
              onChange={e => setSearch(e.target.value)}
            />
            {search && (
              <button aria-label="Clear search" onClick={() => setSearch("")}>
                <X size={13} />
              </button>
            )}
          </label>
        </div>
        {history.isLoading ? (
          <div className="empty-state">
            <Loader2 className="spin" size={22} />
            <p>Retracing your questions…</p>
          </div>
        ) : history.error ? (
          <div className="empty-state">
            <h2>Your history is out of reach for a moment.</h2>
            <p>{history.error.message}</p>
            <button
              className="outline-button"
              onClick={() => history.refetch()}
            >
              <RotateCcw size={14} />
              Try again
            </button>
          </div>
        ) : records.length ? (
          <div className="history-list">
            {records.map(record => (
              <article key={record.id}>
                <button className="history-open" onClick={() => open(record)}>
                  <span className="history-date">
                    {new Date(record.createdAt).toLocaleDateString(undefined, {
                      month: "short",
                      day: "numeric",
                    })}
                  </span>
                  <div>
                    <h2>{record.query}</h2>
                    <p>
                      {record.report.verdict}
                      <span>·</span>
                      {record.sources.length} sources<span>·</span>
                      {record.provider === "local"
                        ? "Local model"
                        : "Managed AI"}
                    </p>
                  </div>
                  <span className="history-score">
                    {record.report.score ?? "—"}
                    <small>/100</small>
                  </span>
                  <ArrowUpRight size={19} />
                </button>
                <button
                  className="history-delete"
                  aria-label={`Delete investigation: ${record.query}`}
                  onClick={() => setConfirm(record)}
                >
                  <Trash2 size={15} />
                </button>
              </article>
            ))}
          </div>
        ) : (
          <div className="empty-state">
            <div className="empty-lines" aria-hidden="true">
              <span />
              <span />
              <span />
            </div>
            <h2>
              {search
                ? "No questions match that search."
                : "Every perspective starts somewhere."}
            </h2>
            <p>
              {search
                ? "Try a different word or clear the search."
                : "Your completed investigations will appear here, ready to revisit whenever curiosity returns."}
            </p>
            {search ? (
              <button className="text-button" onClick={() => setSearch("")}>
                Clear search
                <ArrowRight size={15} />
              </button>
            ) : (
              <Link href="/" className="dark-button">
                Ask your first question
                <ArrowUpRight size={15} />
              </Link>
            )}
          </div>
        )}
        {history.hasNextPage && (
          <div className="history-pagination">
            <p>
              Search includes loaded questions. Load earlier investigations to
              look further back.
            </p>
            <button
              className="outline-button"
              disabled={history.isFetchingNextPage}
              onClick={() => history.fetchNextPage()}
            >
              {history.isFetchingNextPage ? (
                <Loader2 size={14} className="spin" />
              ) : (
                <ArrowRight size={14} />
              )}
              Load earlier investigations
            </button>
          </div>
        )}
        <p className="history-privacy">
          Private to this browser. History is stored in the app’s database and
          linked to a random browser key. Clearing browser storage removes
          access; this is not an account-synced archive.
        </p>
      </motion.main>
      <Footer onSettings={() => setSettings(true)} />
      <ProviderDialog
        open={settings}
        onClose={() => setSettings(false)}
        providers={providers}
      />
      {confirm && (
        <div
          className="dialog-backdrop"
          onClick={() => !deleting && setConfirm(undefined)}
        >
          <section
            className="confirm-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="delete-title"
            onClick={e => e.stopPropagation()}
          >
            <h2 id="delete-title">Leave this question behind?</h2>
            <p>
              This removes “{confirm.query}” and its report from your history.
              This can’t be undone.
            </p>
            {error && (
              <p role="alert" className="composer-error">
                {error}
              </p>
            )}
            <div>
              <button
                className="outline-button"
                disabled={Boolean(deleting)}
                onClick={() => setConfirm(undefined)}
              >
                Keep it
              </button>
              <button
                className="dark-button"
                disabled={Boolean(deleting)}
                onClick={remove}
              >
                {deleting ? (
                  <Loader2 size={14} className="spin" />
                ) : (
                  <Trash2 size={14} />
                )}
                Delete investigation
              </button>
            </div>
          </section>
        </div>
      )}
    </>
  );
}

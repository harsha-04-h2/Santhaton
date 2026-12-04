import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useLocation } from "wouter";
import { ArrowUpRight, Clock3, MessageSquarePlus, Plus } from "lucide-react";
import { getHistory } from "@/lib/python-api";
import type { InvestigationRecord } from "@shared/veritas";
import { BrandMark } from "./VeritasShell";

export default function HistorySidebar() {
  const [location, navigate] = useLocation();
  const [activeId, setActiveId] = useState(
    () => sessionStorage.getItem("veritas-active-record") || ""
  );
  const history = useQuery({
    queryKey: ["sidebar-history"],
    queryFn: () => getHistory(0),
    staleTime: 15_000,
    refetchOnWindowFocus: true,
    retry: 1,
  });
  const records = history.data || [];
  useEffect(() => {
    const onActive = (event: Event) =>
      setActiveId((event as CustomEvent<string>).detail || "");
    const onNewChat = () => setActiveId("");
    window.addEventListener("veritas:active-record", onActive);
    window.addEventListener("veritas:new-chat", onNewChat);
    return () => {
      window.removeEventListener("veritas:active-record", onActive);
      window.removeEventListener("veritas:new-chat", onNewChat);
    };
  }, []);

  function newChat() {
    sessionStorage.removeItem("veritas-open-record");
    sessionStorage.removeItem("veritas-active-record");
    setActiveId("");
    if (location === "/") {
      window.dispatchEvent(new Event("veritas:new-chat"));
    } else {
      navigate("/");
    }
  }
  function open(record: InvestigationRecord) {
    sessionStorage.setItem("veritas-active-record", record.id);
    setActiveId(record.id);
    if (location === "/") {
      window.dispatchEvent(
        new CustomEvent<InvestigationRecord>("veritas:open-record", {
          detail: record,
        })
      );
    } else {
      sessionStorage.setItem("veritas-open-record", JSON.stringify(record));
      navigate("/");
    }
  }
  function dateLabel(value: string) {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    const now = new Date();
    const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
    const entryDay = new Date(
      date.getFullYear(),
      date.getMonth(),
      date.getDate()
    );
    const days = Math.floor(
      (today.getTime() - entryDay.getTime()) / 86_400_000
    );
    if (days <= 0) return "Today";
    if (days === 1) return "Yesterday";
    return date.toLocaleDateString(undefined, {
      month: "short",
      day: "numeric",
    });
  }

  return (
    <aside className="history-sidebar" aria-label="Investigation conversations">
      <div className="sidebar-brand">
        <BrandMark size={26} />
        <span>VERITAS</span>
      </div>
      <button className="sidebar-new-chat" onClick={newChat}>
        <MessageSquarePlus size={16} strokeWidth={1.7} />
        <span>New chat</span>
        <Plus className="sidebar-plus" size={13} />
      </button>
      <div className="sidebar-history-heading">
        <span>RECENT</span>
        <Clock3 size={12} />
      </div>
      <div className="sidebar-conversations" aria-live="polite">
        {records.length ? (
          records.slice(0, 12).map((record, index) => (
            <button
              key={record.id}
              className={`sidebar-conversation ${activeId === record.id ? "selected" : ""}`}
              onClick={() => open(record)}
              title={record.query}
            >
              <span className="sidebar-conversation-title">{record.query}</span>
              <span className="sidebar-conversation-meta">
                {dateLabel(record.createdAt)}
                <i />
                {record.sources.length} sources
              </span>
              {index === 0 && (
                <span className="sidebar-latest" aria-label="Most recent" />
              )}
            </button>
          ))
        ) : (
          <p className="sidebar-empty">
            {history.isLoading
              ? "Finding your recent questions…"
              : history.isError
                ? "Your questions will return when history reconnects."
                : "Your questions will appear here as you explore."}
          </p>
        )}
      </div>
      <Link className="sidebar-view-all" href="/history">
        <span>All investigations</span>
        <ArrowUpRight size={13} />
      </Link>
      <div className="sidebar-footnote">Private to this browser</div>
      <div className="mobile-recent-label">
        <span>RECENT</span>
        {!records.length && (
          <span className="mobile-no-history">No conversations yet</span>
        )}
      </div>
      <div className="mobile-conversations" aria-label="Recent investigations">
        {records.slice(0, 10).map(record => (
          <button
            key={record.id}
            className={`mobile-conversation ${activeId === record.id ? "selected" : ""}`}
            onClick={() => open(record)}
            title={record.query}
          >
            {record.query}
          </button>
        ))}
      </div>
    </aside>
  );
}

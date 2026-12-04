import { useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  ArrowUp,
  Paperclip,
  Link2,
  Type,
  X,
  FileText,
  Image,
  ChevronDown,
  ArrowUpRight,
  Check,
  Loader2,
} from "lucide-react";
import type {
  Attachment,
  InputMode,
  InvestigationInput,
  ProviderMode,
  ProviderStatus,
} from "@shared/veritas";

interface Props {
  query: string;
  setQuery: (value: string) => void;
  onSubmit: (input: InvestigationInput) => void;
  providers?: ProviderStatus;
  onSettings: () => void;
  compact?: boolean;
}
export default function InvestigationComposer({
  query,
  setQuery,
  onSubmit,
  providers,
  onSettings,
  compact,
}: Props) {
  const [mode, setMode] = useState<InputMode>("text");
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [provider, setProvider] = useState<ProviderMode>("local");
  const [menu, setMenu] = useState(false);
  const [error, setError] = useState("");
  const [reading, setReading] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const text = useRef<HTMLTextAreaElement>(null);

  async function addFiles(files: FileList | null) {
    if (!files) return;
    setError("");
    setReading(true);
    try {
      if (files.length !== 1)
        throw new Error(
          "Choose one image or video per investigation."
        );
      const next: Attachment[] = [];
      for (const file of Array.from(files)) {
        const isVideo = /\.(mp4|mov|webm)$/i.test(file.name);
        if (file.size > 3 * 1024 * 1024)
          throw new Error(
            `${file.name} exceeds the upload size limit.`
          );
        const isText = false;
        const isImage = /image\/(jpeg|png|webp)/.test(file.type);
        if (!isVideo && !isImage)
          throw new Error(
            "Choose a JPG, PNG, WebP, MP4, MOV or WebM file."
          );
        if (isText) {
          const content = await file.text();
          if (content.length > 24000)
            throw new Error(
              "This document is a little long. Please upload an excerpt of up to 24,000 characters."
            );
          next.push({
            name: file.name,
            size: file.size,
            type: file.type || "text/plain",
            text: content,
          });
        } else {
          next.push({
            name: file.name,
            size: file.size,
            type: isVideo ? (file.type || 'video/mp4') : file.type,
            file,
          });
        }
      }
      setAttachments(next);
      setMode("file");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setReading(false);
      if (input.current) input.current.value = "";
    }
  }
  function submit() {
    setError("");
    if (!query.trim() && mode !== 'file') {
      setError(
        attachments.length
          ? "Add a question about your attachment."
          : "Start with a question, a claim, or a link."
      );
      text.current?.focus();
      return;
    }
    if (mode === "file" && attachments.length === 0) {
      setError(
        "Attach a supported file, or switch to Text to ask without one."
      );
      return;
    }
    if (mode === "link") {
      try {
        const u = new URL(query.trim());
        if (!["https:", "http:"].includes(u.protocol)) throw new Error();
      } catch {
        setError("Please enter a complete http:// or https:// link.");
        return;
      }
    }
    // Health is advisory; the actual investigation request reports tunnel and backend errors.
    onSubmit({ query: mode === 'file' ? attachments[0].name : query.trim(), mode, attachments: mode === 'file' ? attachments : [], provider: 'local' });
  }
  const modes = [
    { id: "text" as const, label: "Text", icon: Type },
    { id: "link" as const, label: "Link", icon: Link2 },
    { id: "file" as const, label: "File", icon: Paperclip },
  ];
  return (
    <div className={`composer-wrap ${compact ? "compact" : ""}`}>
      <motion.div
        layout
        className="composer"
        transition={{ type: "spring", stiffness: 250, damping: 28 }}
        onDragOver={event => event.preventDefault()}
        onDrop={event => {
          event.preventDefault();
          void addFiles(event.dataTransfer.files);
        }}
      >
        <AnimatePresence mode="wait">
          <motion.div
            key={mode}
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -3 }}
            transition={{ duration: 0.14 }}
          >
            <textarea
              ref={text}
              aria-label={
                mode === "link" ? "Article link" : "Investigation question"
              }
              value={query}
              maxLength={2000}
              onChange={event => setQuery(event.target.value)}
              onKeyDown={event => {
                if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
                  event.preventDefault();
                  submit();
                }
              }}
              placeholder={
                mode === "link"
                  ? "Paste the link you’d like to look into…"
                  : mode === "file"
                    ? "What would you like to know about your file?"
                    : "What would you like to look into?"
              }
              rows={mode === "file" ? 3 : 2}
            />
            {mode === "file" && attachments.length === 0 && (
              <button
                className="file-drop"
                onClick={() => input.current?.click()}
              >
                <Paperclip size={15} /> Drop a file here, or{" "}
                <span>browse files</span>
                <small>Cloud uploads up to 3 MB · video requires Scribe</small>
              </button>
            )}
          </motion.div>
        </AnimatePresence>
        <AnimatePresence>
          {attachments.length > 0 && (
            <motion.div
              className="attachments"
              initial={{ height: 0, opacity: 0 }}
              animate={{ height: "auto", opacity: 1 }}
              exit={{ height: 0, opacity: 0 }}
            >
              {attachments.map((file, i) => (
                <div className="attachment" key={`${file.name}-${i}`}>
                  {file.dataUrl ? <Image size={14} /> : <FileText size={14} />}
                  <span>{file.name}</span>
                  <button
                    aria-label={`Remove ${file.name}`}
                    onClick={() =>
                      setAttachments(all => all.filter((_, j) => i !== j))
                    }
                  >
                    <X size={13} />
                  </button>
                </div>
              ))}
            </motion.div>
          )}
        </AnimatePresence>
        <div className="composer-controls">
          <div
            className="input-modes"
            role="tablist"
            aria-label="Investigation input mode"
          >
            {modes.map(item => (
              <button
                role="tab"
                aria-selected={mode === item.id}
                className={mode === item.id ? "active" : ""}
                key={item.id}
                onClick={() => {
                  setMode(item.id);
                  setError("");
                  text.current?.focus();
                }}
              >
                <item.icon size={14} strokeWidth={1.65} />
                <span>{item.label}</span>
              </button>
            ))}
            <span className="control-divider" />
            <button
              className="attach-button"
              aria-label="Attach a document or image"
              onClick={() => input.current?.click()}
            >
              {reading ? (
                <Loader2 size={14} className="spin" />
              ) : (
                <Paperclip size={14} />
              )}
            </button>
          </div>
          <div className="submit-controls">
            <div className="provider-control">
              <button aria-expanded={menu} onClick={() => setMenu(!menu)}>
                <span className="research-spark">✳</span>
                <span>
                  {provider === "local" ? "Local research" : "Deep research"}
                </span>
                <ChevronDown size={12} />
              </button>
              <AnimatePresence>
                {menu && (
                  <motion.div
                    className="provider-menu"
                    initial={{ opacity: 0, y: 6 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={{ opacity: 0, y: 6 }}
                  >
                    <button
                      onClick={() => {
                        setProvider("local");
                        setMenu(false);
                      }}
                    >
                      <span>
                        VERITAS Intelligence
                        <small>Source-grounded, local Qwen</small>
                      </span>
                      {provider === "local" && <Check size={15} />}
                    </button>
                    <button
                      onClick={() => {
                        if (providers?.local) {
                          setProvider("local");
                          setMenu(false);
                        } else {
                          onSettings();
                          setMenu(false);
                        }
                      }}
                    >
                      <span>
                        Local model
                        <small>
                          {providers?.local
                            ? "Connected on your server"
                            : "Connection required"}
                        </small>
                      </span>
                      {provider === "local" ? (
                        <Check size={15} />
                      ) : (
                        <ArrowUpRight size={14} />
                      )}
                    </button>
                  </motion.div>
                )}
              </AnimatePresence>
            </div>
            <button
              className="submit-button"
              aria-label="Start investigation"
              disabled={reading}
              onClick={submit}
            >
              <ArrowUp size={20} strokeWidth={1.8} />
            </button>
          </div>
        </div>
        <input
          hidden
          type="file"
          ref={input}
          accept=".jpg,.jpeg,.png,.webp,.mp4,.mov,.webm"
          onChange={event => void addFiles(event.target.files)}
        />
      </motion.div>
      {error && (
        <p role="alert" className="composer-error">
          {error}
        </p>
      )}
      <div className="composer-hint">
        <span>
          <span className="tiny-dot" />
          Built for evidence. Not assumptions.
        </span>
        <span className="keyboard-hint">⌘ / Ctrl + Enter</span>
      </div>
    </div>
  );
}

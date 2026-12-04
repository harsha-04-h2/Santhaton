import { Link, useLocation } from "wouter";
import { AnimatePresence, motion } from "framer-motion";
import {
  ArrowUpRight,
  X,
  SlidersHorizontal,
  ExternalLink,
  Check,
} from "lucide-react";
import type { ProviderStatus } from "@shared/veritas";
import { useDialog } from "@/lib/use-dialog";

export function BrandMark({ size = 30 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 38 38"
      fill="none"
      aria-hidden="true"
    >
      <path d="M5 8L19 31L33 8" stroke="currentColor" strokeWidth="1.5" />
      <path
        d="M9 8L19 25L29 8M13 8L19 18L25 8"
        stroke="currentColor"
        strokeWidth="1"
      />
      <path d="M19 3V8" stroke="currentColor" strokeWidth="1" />
    </svg>
  );
}
export function Header() {
  const [location] = useLocation();
  return (
    <header className="site-header">
      <Link href="/" className="brand" aria-label="VERITAS home">
        <BrandMark />
        <span>VERITAS</span>
      </Link>
      <nav className="main-nav" aria-label="Main navigation">
        <Link href="/" className={location === "/" ? "active" : ""}>
          Investigate
        </Link>
        <Link
          href="/history"
          className={location === "/history" ? "active" : ""}
        >
          History
        </Link>
        <Link href="/models" className={location === "/models" ? "active" : ""}>
          Model lab
        </Link>
      </nav>
      <Link href="/about" className="approach-link">
        Our approach
        <ArrowUpRight size={14} />
      </Link>
    </header>
  );
}
export function Footer({ onSettings }: { onSettings: () => void }) {
  return (
    <footer className="site-footer">
      <span>© {new Date().getFullYear()} VERITAS</span>
      <p>A little skepticism. A lot more clarity.</p>
      <button onClick={onSettings}>
        <SlidersHorizontal size={13} />
        Intelligence settings
      </button>
    </footer>
  );
}
export function ProviderDialog({
  open,
  onClose,
  providers,
}: {
  open: boolean;
  onClose: () => void;
  providers?: ProviderStatus;
}) {
  useDialog(open, onClose);
  return (
    <AnimatePresence>
      {open && (
        <motion.div
          className="dialog-backdrop"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          onClick={onClose}
        >
          <motion.section
            role="dialog"
            aria-modal="true"
            aria-labelledby="provider-title"
            className="settings-dialog"
            initial={{ opacity: 0, y: 20, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 10 }}
            onClick={event => event.stopPropagation()}
          >
            <button
              className="dialog-close"
              aria-label="Close settings"
              autoFocus
              onClick={onClose}
            >
              <X size={19} />
            </button>
            <span className="eyebrow">UNDER THE SURFACE</span>
            <h2 id="provider-title">Intelligence, on your terms.</h2>
            <p className="dialog-intro">
              Know what’s connected. Choose how your questions are explored.
            </p>
            <div className="provider-row">
              <div>
                <h3>VERITAS Intelligence</h3>
                <p>Authenticated research backend · source-grounded synthesis</p>
              </div>
                <span
                className={`connection-status ${providers?.backendReachable ? "connected" : ""}`}
              >
                <i />
                {providers
                  ? providers.backendReachable
                    ? "Available"
                    : "Not connected"
                  : "Checking…"}
              </span>
            </div>
            <div className="provider-row">
              <div>
                <h3>Research sources</h3>
                <p>
                  {providers?.research?.join(" · ") ||
                    "Checking available research providers…"}
                </p>
              </div>
              <ExternalLink size={16} className="muted" />
            </div>
            <div className="provider-row">
              <div>
                <h3>Research intelligence</h3>
                <p>Server-side reasoning with Groq or configured local backend</p>
              </div>
              <span
                className={`connection-status ${providers?.local ? "connected" : ""}`}
              >
                <i />
                {providers?.local ? "Connected" : "Not connected"}
              </span>
            </div>
            <div className="local-instructions">
              <h4>
                {providers?.local
                  ? "Your research backend is reachable."
                  : "Connect your research backend."}
              </h4>
              <p>
                Cloud investigations use Groq and Tavily. Provider keys are configured only in the server environment.
              </p>
              <code>
                GROQ_API_KEY=server-side-only
                <br />TAVILY_API_KEY=server-side-only
              </code>
              <p>
                Investigations are sent to the configured server. History is stored in your browser.
              </p>
            </div>
            <div className="settings-note">
              <Check size={15} />
              <p>
                Provider credentials stay on the server. No provider key is shipped to the browser.
              </p>
            </div>
            <button className="dark-button" onClick={onClose}>
              Understood
            </button>
          </motion.section>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

import { motion } from "framer-motion";
import type { EvidenceSource } from "@shared/veritas";
import { ArrowUpRight } from "lucide-react";

const colors = {
  supporting: "#7f9d8e",
  contradicting: "#bd8e84",
  inconclusive: "#aaa79b",
};
export default function EvidenceGraph({
  sources,
  selected,
  onSelect,
}: {
  sources: EvidenceSource[];
  selected?: string;
  onSelect: (id: string) => void;
}) {
  const displayed = sources.slice(0, 8);
  const nodes = displayed.map((source, i) => {
    const angle =
      -Math.PI / 2 + (i * Math.PI * 2) / Math.max(displayed.length, 1);
    return {
      source,
      x: 400 + Math.cos(angle) * 265,
      y: 245 + Math.sin(angle) * 175,
    };
  });
  const active = sources.find(source => source.id === selected);
  return (
    <div className="evidence-network">
      <div className="network-caption">
        <span className="eyebrow">CONNECTED EVIDENCE</span>
        <span>{sources.length} sources · select a connection</span>
      </div>
      <svg
        className="evidence-svg"
        viewBox="0 0 800 490"
        role="group"
        aria-label="Interactive evidence network"
      >
        <defs>
          <radialGradient id="network-center">
            <stop stopColor="#f0f4f1" />
            <stop offset="1" stopColor="#ffffff" />
          </radialGradient>
        </defs>
        {[85, 155, 220].map(radius => (
          <circle
            key={radius}
            cx="400"
            cy="245"
            r={radius}
            fill="none"
            stroke="#ebece8"
            strokeWidth="0.7"
            strokeDasharray={radius === 220 ? "2 7" : undefined}
          />
        ))}
        {nodes.map(({ source, x, y }, i) => (
          <g key={source.id}>
            <motion.path
              initial={{ pathLength: 0 }}
              animate={{ pathLength: 1 }}
              transition={{ delay: i * 0.08, duration: 0.8 }}
              d={`M 400 245 Q ${(400 + x) / 2 + 30} ${(245 + y) / 2 - 20} ${x} ${y}`}
              stroke={colors[source.stance]}
              opacity={selected && source.id !== selected ? 0.2 : 0.65}
              strokeWidth={source.id === selected ? 1.8 : 1}
              fill="none"
            />
            <g
              role="button"
              tabIndex={0}
              aria-label={`Select source: ${source.title}`}
              aria-pressed={selected === source.id}
              onClick={() => onSelect(source.id)}
              onKeyDown={event => {
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  onSelect(source.id);
                }
              }}
              className="network-node"
            >
              <circle
                cx={x}
                cy={y}
                r={source.id === selected ? 24 : 19}
                fill="white"
                stroke={colors[source.stance]}
                strokeWidth={source.id === selected ? 1.6 : 0.8}
              />
              <circle cx={x} cy={y} r="4" fill={colors[source.stance]} />
              <text
                x={x}
                y={y + 40}
                textAnchor="middle"
                fontSize="11"
                fill="#63675f"
              >
                {source.publisher.length > 22
                  ? source.publisher.slice(0, 22) + "…"
                  : source.publisher}
              </text>
              <text
                x={x}
                y={y + 56}
                textAnchor="middle"
                fontSize="9"
                fill="#9b9d96"
              >
                SOURCE {String(i + 1).padStart(2, "0")}
              </text>
            </g>
          </g>
        ))}
        <circle
          cx="400"
          cy="245"
          r="53"
          fill="url(#network-center)"
          stroke="#d9e1db"
          strokeWidth="0.8"
        />
        <text
          x="400"
          y="242"
          textAnchor="middle"
          fontSize="11"
          letterSpacing="2"
          fill="#434f46"
        >
          VERITAS
        </text>
        <text x="400" y="260" textAnchor="middle" fontSize="9" fill="#92988f">
          THE QUESTION
        </text>
      </svg>
      <div className="network-legend">
        <span>
          <i style={{ background: colors.supporting }} />
          Supporting
        </span>
        <span>
          <i style={{ background: colors.contradicting }} />
          Contradicting
        </span>
        <span>
          <i style={{ background: colors.inconclusive }} />
          Inconclusive
        </span>
      </div>
      {active && (
        <motion.div
          key={active.id}
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          className="network-selected"
        >
          <div>
            <span className={`stance ${active.stance}`}>{active.stance}</span>
            <h3>{active.title}</h3>
            <p>{active.excerpt}</p>
          </div>
          <a
            href={active.url}
            target="_blank"
            rel="noreferrer"
            aria-label={`Open ${active.title}`}
          >
            <ArrowUpRight size={20} />
          </a>
        </motion.div>
      )}
    </div>
  );
}

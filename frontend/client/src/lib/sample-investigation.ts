import type { InvestigationRecord } from "@shared/veritas";

// An interface example, not a live investigation. The score is illustrative.
// Source summaries were checked against the FDA and EFSA official pages on 2026-12-04.
export const sampleInvestigation: InvestigationRecord = {
  id: "example-coffee",
  query: "Does coffee actually help you focus?",
  mode: "text",
  provider: "managed",
  createdAt: "2026-12-04T08:00:00.000Z",
  isDemo: true,
  sources: [
    {
      id: "efsa-caffeine",
      title: "Caffeine: alertness, intake, and the importance of timing",
      publisher: "European Food Safety Authority",
      url: "https://www.efsa.europa.eu/en/topics/topic/caffeine",
      excerpt:
        "EFSA explains that moderate doses of caffeine increase alertness and reduce sleepiness. It also notes that 100 mg close to bedtime can affect sleep in some adults. Alertness is not the same as a lasting improvement in complex work.",
      stance: "supporting",
      year: "2017",
      kind: "Scientific assessment",
    },
    {
      id: "fda-caffeine",
      title: "Spilling the Beans: How Much Caffeine is Too Much?",
      publisher: "U.S. Food & Drug Administration",
      url: "https://www.fda.gov/consumers/consumer-updates/spilling-beans-how-much-caffeine-too-much",
      excerpt:
        "FDA guidance emphasizes wide differences in sensitivity. Excess caffeine can cause anxiety, jitters, and sleep disruption. This safety guidance provides context, rather than directly measuring how well people focus.",
      stance: "inconclusive",
      year: "2024",
      kind: "Public health guidance",
    },
  ],
  report: {
    score: 78,
    verdict: "Supported, with context",
    summary:
      "Caffeine can make you more alert. Whether that translates into better focus depends on the person, the amount, and the timing. The evidence supports a narrower claim than “more coffee means better work.”",
    findings: [
      "Moderate caffeine intake can increase alertness and reduce sleepiness, according to EFSA.",
      "More is not necessarily better: excess caffeine may bring anxiety and disrupted sleep, as the FDA explains.",
      "These two guidance sources do not establish a lasting improvement in complex cognitive performance.",
    ],
    limitations:
      "This is a curated interface example with an illustrative score—not a live research result, a validated probability, or personal medical advice. The source summaries are paraphrases of official guidance; read the originals for context.",
    model: "Curated example",
  },
};

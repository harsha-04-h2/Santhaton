import type { EvidenceSource, InvestigationInput } from "@shared/veritas";

const CROSSREF_URL = "https://api.crossref.org/works";
const WIKIPEDIA_API = "https://en.wikipedia.org/w/api.php";
const SOURCE_TIMEOUT_MS = 15_000;
const MAX_SOURCES = 6;

function stripMarkup(value: unknown): string {
  if (typeof value !== "string") return "";
  return value
    .replace(/<[^>]*>/g, " ")
    .replace(/&nbsp;/gi, " ")
    .replace(/&amp;/gi, "&")
    .replace(/&lt;/gi, "<")
    .replace(/&gt;/gi, ">")
    .replace(/&quot;/gi, '"')
    .replace(/&#39;|&apos;/gi, "'")
    .replace(/&#(\d+);/g, (_match, code: string) =>
      String.fromCodePoint(Math.min(0x10ffff, Number(code)))
    )
    .replace(/\s+/g, " ")
    .trim();
}

function yearFrom(item: Record<string, unknown>): string | undefined {
  for (const key of [
    "published-print",
    "published-online",
    "issued",
    "created",
  ]) {
    const date = item[key] as { "date-parts"?: unknown } | undefined;
    const parts = date?.["date-parts"];
    const year =
      Array.isArray(parts) && Array.isArray(parts[0]) ? parts[0][0] : undefined;
    if (typeof year === "number" && year > 1000 && year < 3000)
      return String(year);
  }
  return undefined;
}

function safeSourceUrl(value: unknown): string | undefined {
  if (typeof value !== "string") return undefined;
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:"
      ? url.toString()
      : undefined;
  } catch {
    return undefined;
  }
}

export function sourceSearchQuery(input: InvestigationInput): string {
  if (input.mode !== "link") return input.query.trim().slice(0, 500);
  try {
    const url = new URL(input.query.trim());
    const rawTerms = `${url.hostname} ${url.pathname} ${url.search}`;
    let decodedTerms = rawTerms;
    try {
      decodedTerms = decodeURIComponent(rawTerms);
    } catch {
      /* Malformed escapes remain ordinary search text. */
    }
    const terms = decodedTerms
      .replace(/[/?&=._-]+/g, " ")
      .replace(/\s+/g, " ")
      .trim();
    return terms.slice(0, 500) || url.hostname;
  } catch {
    return input.query.trim().slice(0, 500);
  }
}

function sourceId(prefix: string, value: string): string {
  return `${prefix}-${value.replace(/[^a-zA-Z0-9._-]/g, "-").slice(0, 100)}`;
}

async function fetchJson(url: URL, signal: AbortSignal): Promise<unknown> {
  const response = await fetch(url, {
    headers: {
      Accept: "application/json",
      "User-Agent": "VERITAS/1.0 (evidence discovery; server research client)",
    },
    signal: AbortSignal.any([signal, AbortSignal.timeout(SOURCE_TIMEOUT_MS)]),
    redirect: "error",
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

export async function searchCrossref(
  query: string,
  signal: AbortSignal
): Promise<EvidenceSource[]> {
  const url = new URL(CROSSREF_URL);
  url.searchParams.set("query.bibliographic", query);
  url.searchParams.set("rows", "4");
  url.searchParams.set(
    "select",
    "DOI,title,publisher,URL,abstract,published-print,published-online,issued,created,type"
  );
  const body = (await fetchJson(url, signal)) as {
    message?: { items?: unknown };
  };
  const items = body.message?.items;
  if (!Array.isArray(items)) return [];
  return items.slice(0, 4).flatMap((raw): EvidenceSource[] => {
    if (!raw || typeof raw !== "object") return [];
    const item = raw as Record<string, unknown>;
    const titles = item.title;
    const title =
      Array.isArray(titles) && typeof titles[0] === "string"
        ? titles[0].trim()
        : "";
    if (!title) return [];
    const doi = typeof item.DOI === "string" ? item.DOI.trim() : "";
    const doiUrl = doi
      ? `https://doi.org/${doi.split("/").map(encodeURIComponent).join("/")}`
      : undefined;
    const link = doiUrl ?? safeSourceUrl(item.URL);
    if (!link) return [];
    const excerpt =
      stripMarkup(item.abstract).slice(0, 850) ||
      "Crossref bibliographic record; abstract not supplied.";
    return [
      {
        id: sourceId("crossref", doi || title),
        title: title.slice(0, 240),
        publisher:
          typeof item.publisher === "string" && item.publisher.trim()
            ? item.publisher.trim().slice(0, 180)
            : "Crossref-indexed publication",
        url: link,
        excerpt,
        stance: "inconclusive",
        ...(yearFrom(item) ? { year: yearFrom(item) } : {}),
        kind:
          typeof item.type === "string"
            ? item.type.slice(0, 80)
            : "research publication",
      },
    ];
  });
}

export async function searchWikipedia(
  query: string,
  signal: AbortSignal
): Promise<EvidenceSource[]> {
  const url = new URL(WIKIPEDIA_API);
  url.searchParams.set("action", "query");
  url.searchParams.set("generator", "search");
  url.searchParams.set("gsrsearch", query);
  url.searchParams.set("gsrlimit", "3");
  url.searchParams.set("prop", "extracts|info");
  url.searchParams.set("exintro", "1");
  url.searchParams.set("explaintext", "1");
  url.searchParams.set("inprop", "url");
  url.searchParams.set("format", "json");
  const body = (await fetchJson(url, signal)) as {
    query?: { pages?: Record<string, unknown> };
  };
  const pages = body.query?.pages;
  if (!pages || typeof pages !== "object") return [];
  return Object.values(pages)
    .slice(0, 3)
    .flatMap((raw): EvidenceSource[] => {
      if (!raw || typeof raw !== "object") return [];
      const page = raw as Record<string, unknown>;
      const title = typeof page.title === "string" ? page.title : "";
      const articleUrl = safeSourceUrl(page.fullurl);
      if (!title || !articleUrl) return [];
      const excerpt = stripMarkup(page.extract).slice(0, 850);
      return [
        {
          id: sourceId("wikipedia", String(page.pageid ?? title)),
          title: title.slice(0, 240),
          publisher: "Wikipedia",
          url: articleUrl,
          excerpt: excerpt || "Wikipedia article summary was empty.",
          stance: "inconclusive",
          kind: "encyclopedia",
        },
      ];
    });
}

export async function discoverSources(
  input: InvestigationInput,
  signal: AbortSignal,
  onSource: (source: EvidenceSource) => void
): Promise<{ sources: EvidenceSource[]; limitations: string[] }> {
  const query = sourceSearchQuery(input);
  const sources: EvidenceSource[] = [];
  const limitations: string[] = [];
  const seen = new Set<string>();
  const add = (items: EvidenceSource[]) => {
    for (const source of items) {
      if (sources.length >= MAX_SOURCES || seen.has(source.url)) continue;
      seen.add(source.url);
      sources.push(source);
      onSource(source);
    }
  };
  const providers: Array<[string, () => Promise<EvidenceSource[]>]> = [
    ["Crossref", () => searchCrossref(query, signal)],
    ["Wikipedia", () => searchWikipedia(query, signal)],
  ];
  await Promise.all(
    providers.map(async ([name, run]) => {
      try {
        add(await run());
      } catch (error) {
        if (signal.aborted) return;
        limitations.push(
          `${name} source search was unavailable (${error instanceof Error ? error.message.slice(0, 100) : "request failed"}).`
        );
      }
    })
  );
  if (signal.aborted)
    throw new DOMException("Research cancelled", "AbortError");
  if (sources.length === 0 && limitations.length === 0)
    limitations.push(
      "The selected public sources returned no matching records."
    );
  if (input.mode === "link")
    limitations.push(
      "The supplied link was not fetched. Its page content was not read; source discovery used only the visible URL text and hostname to reduce server-side request-forgery risk."
    );
  return { sources, limitations };
}

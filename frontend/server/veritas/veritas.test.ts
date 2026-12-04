import express from "express";
import { afterEach, describe, expect, it, vi } from "vitest";
import type {
  EvidenceSource,
  InvestigationRecord,
  ResearchEvent,
} from "../../shared/veritas";
import {
  createVeritasRouter,
  hashVeritasSession,
  validateBenchmark,
  validateInvestigationInput,
  type HistoryStore,
  type VeritasDependencies,
} from "./routes";
import type { CatalogModel } from "./adapters";

const model: CatalogModel = {
  id: "gemini-3.5-flash-lite",
  name: "Gemini Flash Lite",
  provider: "Google",
  description: "Default model for fast, low-cost text generation.",
  supportsVision: false,
};
const sessionA =
  "123e4567-e89b-42d3-a456-426614174000123e4567-e89b-42d3-a456-426614174000";
const sessionB =
  "223e4567-e89b-42d3-a456-426614174000123e4567-e89b-42d3-a456-426614174000";
const sources: EvidenceSource[] = [
  {
    id: "crossref-a",
    title: "Study A",
    publisher: "Journal One",
    url: "https://doi.org/10.1000/a",
    excerpt: "A substantial source abstract. ".repeat(8),
    stance: "inconclusive",
    year: "2024",
    kind: "journal-article",
  },
  {
    id: "crossref-b",
    title: "Study B",
    publisher: "Journal Two",
    url: "https://doi.org/10.1000/b",
    excerpt: "A second substantial source abstract. ".repeat(8),
    stance: "inconclusive",
    year: "2023",
    kind: "journal-article",
  },
];

class MemoryStore implements HistoryStore {
  rows = new Map<string, InvestigationRecord>();
  async list(sessionHash: string, offset = 0) {
    return [...this.rows.values()]
      .filter(
        row => this.rows.get(row.id) && this.owners.get(row.id) === sessionHash
      )
      .slice(offset, offset + 40);
  }
  async get(sessionHash: string, id: string) {
    return this.owners.get(id) === sessionHash ? this.rows.get(id) : undefined;
  }
  async save(sessionHash: string, record: InvestigationRecord) {
    this.rows.set(record.id, record);
    this.owners.set(record.id, sessionHash);
  }
  async delete(sessionHash: string, id: string) {
    if (this.owners.get(id) !== sessionHash) return false;
    this.owners.delete(id);
    return this.rows.delete(id);
  }
  owners = new Map<string, string>();
}

function makeDeps(store: MemoryStore): VeritasDependencies {
  const complete: VeritasDependencies["complete"] = vi.fn(async options => {
    const response = options.stream
      ? JSON.stringify({
          score: 71,
          verdict: "Some support, with limitations.",
          summary: "The supplied excerpts offer limited, mixed evidence.",
          findings: [`Two papers discuss the question [${sources[0].id}]`],
          limitations: "Abstracts are not full papers.",
          sourceStances: [
            { id: sources[0].id, stance: "supporting" },
            { id: sources[1].id, stance: "inconclusive" },
          ],
        })
      : "Mock benchmark response";
    if (options.stream) options.onDelta?.(response.slice(0, 28));
    if (options.stream) options.onDelta?.(response.slice(28));
    return {
      text: response,
      usage: { promptTokens: 20, completionTokens: 12 },
    };
  });
  const discover: VeritasDependencies["discover"] = vi.fn(
    async (_input, _signal, onSource) => {
      for (const source of sources) onSource(source);
      return { sources, limitations: [] };
    }
  );
  return {
    getModels: vi.fn(async () => [model]),
    discover,
    complete,
    store,
  };
}

async function serve(
  dependencies: Partial<VeritasDependencies>,
  run: (base: string) => Promise<void>
) {
  const app = express();
  app.use(express.json({ limit: "16mb" }));
  app.use("/api/veritas", createVeritasRouter(dependencies));
  const server = app.listen(0, "127.0.0.1");
  await new Promise<void>(resolve => server.once("listening", resolve));
  const address = server.address();
  if (!address || typeof address === "string")
    throw new Error("Test server did not bind a port.");
  try {
    await run(`http://127.0.0.1:${address.port}/api/veritas`);
  } finally {
    await new Promise<void>((resolve, reject) =>
      server.close(error => (error ? reject(error) : resolve()))
    );
  }
}

function headers(token = sessionA) {
  return { "Content-Type": "application/json", "X-Veritas-Session": token };
}

function parseEvents(body: string): ResearchEvent[] {
  return body.split("\n\n").flatMap(block => {
    const line = block.split("\n").find(value => value.startsWith("data:"));
    if (!line) return [];
    try {
      return [JSON.parse(line.slice(5).trim()) as ResearchEvent];
    } catch {
      return [];
    }
  });
}

afterEach(() => vi.restoreAllMocks());

describe("VERITAS backend validation", () => {
  it("rejects oversized or unsupported attachments and unsafe mode inputs", () => {
    expect(
      validateInvestigationInput({
        query: "x",
        mode: "unknown",
        provider: "managed",
        attachments: [],
      }).error
    ).toBeTruthy();
    expect(
      validateInvestigationInput({
        query: "x",
        mode: "file",
        provider: "managed",
        attachments: [],
      }).error
    ).toMatch(/Attach a supported file/);
    expect(
      validateInvestigationInput({
        query: "x",
        mode: "text",
        provider: "managed",
        attachments: [
          { name: "bad.pdf", type: "application/pdf", size: 10, text: "hello" },
        ],
      }).error
    ).toMatch(/supported text format/);
    expect(
      validateInvestigationInput({
        query: "x",
        mode: "text",
        provider: "managed",
        attachments: [
          {
            name: "bad.svg",
            type: "image/svg+xml",
            size: 10,
            dataUrl: "data:image/svg+xml;base64,PHN2Zz4=",
          },
        ],
      }).error
    ).toMatch(/supported image/);
    expect(
      validateInvestigationInput({
        query: "x",
        mode: "text",
        provider: "managed",
        attachments: [
          {
            name: "page.html",
            type: "text/html",
            size: 10,
            text: "<p>hello</p>",
          },
        ],
      }).error
    ).toMatch(/supported text format/);
    expect(
      validateInvestigationInput({
        query: "x",
        mode: "text",
        provider: "managed",
        attachments: [],
        padding: "a".repeat(13 * 1024 * 1024),
      }).error
    ).toMatch(/13 MB/);
  });

  it("accepts all three advertised 3-MiB images after Base64 expansion", () => {
    const dataUrl = `data:image/jpeg;base64,${"A".repeat(4 * 1024 * 1024)}`;
    const attachments = Array.from({ length: 3 }, (_, i) => ({
      name: `image-${i}.jpg`,
      type: "image/jpeg",
      size: 3 * 1024 * 1024,
      dataUrl,
    }));
    expect(
      validateInvestigationInput({
        query: "Compare these images",
        mode: "file",
        provider: "managed",
        attachments,
      }).error
    ).toBeUndefined();
  });

  it("requires explicit benchmark confirmation and caps models at three", () => {
    expect(
      validateBenchmark({ query: "test", models: [model.id] }).error
    ).toMatch(/Confirm/);
    expect(
      validateBenchmark({
        confirmed: true,
        query: "test",
        models: ["a", "b", "c", "d"],
      }).error
    ).toMatch(/one and three/);
    expect(
      validateBenchmark({ confirmed: true, query: "test", models: ["a", "a"] })
        .error
    ).toMatch(/only once/);
  });

  it("hashes browser tokens without retaining the raw session key", () => {
    expect(hashVeritasSession(sessionA)).toMatch(/^[a-f0-9]{64}$/);
    expect(hashVeritasSession(sessionA)).not.toBe(sessionA);
  });
});

describe("VERITAS route workflows with mocked providers", () => {
  it("exposes earlier history pages without exposing another session's records", async () => {
    const store = new MemoryStore();
    const deps = makeDeps(store);
    for (let i = 0; i < 45; i++) {
      await store.save(hashVeritasSession(sessionA), {
        id: `00000000-0000-4000-8000-${String(i).padStart(12, "0")}`,
        query: `Question ${i}`,
        mode: "text",
        provider: "managed",
        createdAt: new Date().toISOString(),
        sources: [],
        report: {
          score: null,
          verdict: "Mock",
          summary: "Mock",
          findings: [],
          limitations: "Mock only",
          model: model.id,
        },
      });
    }
    await serve(deps, async base => {
      expect(
        (await (await fetch(`${base}/history`, { headers: headers() })).json())
          .length
      ).toBe(40);
      const earlier = (await (
        await fetch(`${base}/history?offset=40`, { headers: headers() })
      ).json()) as InvestigationRecord[];
      expect(earlier).toHaveLength(5);
      expect(earlier[0].query).toBe("Question 40");
      expect(
        await (
          await fetch(`${base}/history?offset=40`, {
            headers: headers(sessionB),
          })
        ).json()
      ).toEqual([]);
      expect(
        (await fetch(`${base}/history?offset=-1`, { headers: headers() }))
          .status
      ).toBe(400);
      expect(
        (await fetch(`${base}/history?offset=invalid`, { headers: headers() }))
          .status
      ).toBe(400);
    });
  });

  it("streams sources and grounded report, then enforces private history ownership and deletion", async () => {
    const store = new MemoryStore();
    const deps = makeDeps(store);
    await serve(deps, async base => {
      const response = await fetch(`${base}/investigate`, {
        method: "POST",
        headers: headers(),
        body: JSON.stringify({
          query: "Do these results support the claim?",
          mode: "text",
          provider: "managed",
          attachments: [],
        }),
      });
      expect(response.status).toBe(200);
      const events = parseEvents(await response.text());
      expect(
        events.some(event => event.type === "stage" && event.stage === 0)
      ).toBe(true);
      expect(
        events.filter(event => event.type === "source").length
      ).toBeGreaterThanOrEqual(4);
      expect(events.some(event => event.type === "delta")).toBe(true);
      const resultEvent = events.find(
        (event): event is Extract<ResearchEvent, { type: "result" }> =>
          event.type === "result"
      );
      expect(resultEvent).toBeTruthy();
      expect(resultEvent!.investigation.report.score).toBe(71);
      expect(resultEvent!.investigation.sources[0].stance).toBe("supporting");
      expect(deps.complete).toHaveBeenCalledTimes(1);

      const ownHistory = await fetch(`${base}/history`, { headers: headers() });
      expect(ownHistory.status).toBe(200);
      const ownRecords = (await ownHistory.json()) as InvestigationRecord[];
      expect(ownRecords).toHaveLength(1);
      const recordId = ownRecords[0].id;
      const otherHistory = await fetch(`${base}/history`, {
        headers: headers(sessionB),
      });
      expect(await otherHistory.json()).toEqual([]);
      expect(
        (
          await fetch(`${base}/history/${recordId}`, {
            headers: headers(sessionB),
          })
        ).status
      ).toBe(404);
      expect(
        (
          await fetch(`${base}/history/${recordId}`, {
            method: "DELETE",
            headers: headers(sessionB),
          })
        ).status
      ).toBe(404);
      expect(
        (await fetch(`${base}/history`, { headers: headers() })).status
      ).toBe(200);
      expect(
        (
          await fetch(`${base}/history/${recordId}`, {
            method: "DELETE",
            headers: headers(),
          })
        ).status
      ).toBe(200);
      expect(
        (await (
          await fetch(`${base}/history`, { headers: headers() })
        ).json()) as unknown[]
      ).toHaveLength(0);
    });
  });

  it("does not call models when session or benchmark confirmation is invalid and bounds valid calls", async () => {
    const store = new MemoryStore();
    const deps = makeDeps(store);
    await serve(deps, async base => {
      const invalidSession = await fetch(`${base}/history`, {
        headers: { "Content-Type": "application/json" },
      });
      expect(invalidSession.status).toBe(400);
      const unconfirmed = await fetch(`${base}/benchmark`, {
        method: "POST",
        headers: headers(),
        body: JSON.stringify({ query: "short prompt", models: [model.id] }),
      });
      expect(unconfirmed.status).toBe(400);
      expect(deps.complete).not.toHaveBeenCalled();
      const tooMany = await fetch(`${base}/benchmark`, {
        method: "POST",
        headers: headers(),
        body: JSON.stringify({
          confirmed: true,
          query: "short prompt",
          models: [model.id, "a", "b", "c"],
        }),
      });
      expect(tooMany.status).toBe(400);
      const allowed = await fetch(`${base}/benchmark`, {
        method: "POST",
        headers: headers(),
        body: JSON.stringify({
          confirmed: true,
          query: "short prompt",
          models: [model.id],
        }),
      });
      expect(allowed.status).toBe(200);
      const body = (await allowed.json()) as {
        results: Array<{ model: string; latencyMs: number; text: string }>;
      };
      expect(body.results).toHaveLength(1);
      expect(body.results[0].model).toBe(model.id);
      expect(body.results[0].text).toBe("Mock benchmark response");
      expect(deps.complete).toHaveBeenCalledTimes(1);
    });
  });

  it("auto-selects a catalog multimodal model for an image when no model was specified", async () => {
    const store = new MemoryStore();
    const deps = makeDeps(store);
    const visionModel: CatalogModel = {
      id: "gemini-3.8-flash",
      name: "Gemini Flash",
      provider: "Google",
      description: "Long context and multimodal tasks.",
      supportsVision: true,
    };
    deps.getModels = vi.fn(async () => [model, visionModel]);
    await serve(deps, async base => {
      const response = await fetch(`${base}/investigate`, {
        method: "POST",
        headers: headers(),
        body: JSON.stringify({
          query: "What is visible in this image?",
          mode: "file",
          provider: "managed",
          attachments: [
            {
              name: "sample.webp",
              type: "image/webp",
              size: 1,
              dataUrl: "data:image/webp;base64,eA==",
            },
          ],
        }),
      });
      expect(response.status).toBe(200);
      const events = parseEvents(await response.text());
      expect(events.some(event => event.type === "result")).toBe(true);
      expect(deps.complete).toHaveBeenCalledTimes(1);
      expect(vi.mocked(deps.complete).mock.calls[0]?.[0]?.model).toBe(
        visionModel.id
      );
    });
  });

  it("returns provider models only from the injected live catalog", async () => {
    const store = new MemoryStore();
    const deps = makeDeps(store);
    await serve(deps, async base => {
      const response = await fetch(`${base}/providers`, { headers: headers() });
      const body = (await response.json()) as {
        managed: boolean;
        models: Array<{ id: string }>;
        defaultModel?: string;
        research: string[];
      };
      expect(body.managed).toBe(true);
      expect(body.models.map(item => item.id)).toEqual([model.id]);
      expect(body.defaultModel).toBe(model.id);
      expect(body.research).toEqual(["Crossref", "Wikipedia"]);
    });
  });
});

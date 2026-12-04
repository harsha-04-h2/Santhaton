import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { api, investigate } from "./veritas-api";
import type { ResearchEvent } from "../../../shared/veritas";

const headers = new Map<string, string>();
beforeEach(() => {
  headers.clear();
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => headers.get(key) || null,
    setItem: (key: string, value: string) => headers.set(key, value),
  });
});
afterEach(() => vi.unstubAllGlobals());
const input = {
  query: "Does evidence support this claim?",
  mode: "text" as const,
  provider: "managed" as const,
  attachments: [],
};

describe("research stream client", () => {
  it("parses split event chunks, emits the result, and scopes requests to a random browser key", async () => {
    const events: ResearchEvent[] = [];
    const chunks = [
      'data: {"type":"sta',
      'ge","stage":1,"message":"Discovering"}\n\n',
      'data: {"type":"result","investigation":{"id":"test"}}\n\n',
    ];
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        new ReadableStream({
          start(controller) {
            chunks.forEach(chunk =>
              controller.enqueue(new TextEncoder().encode(chunk))
            );
            controller.close();
          },
        }),
        { status: 200 }
      )
    );
    vi.stubGlobal("fetch", fetchMock);
    await investigate(
      input,
      event => events.push(event),
      new AbortController().signal
    );
    expect(events.map(event => event.type)).toEqual(["stage", "result"]);
    const requestHeaders = fetchMock.mock.calls[0][1].headers;
    expect(requestHeaders["X-Veritas-Session"]).toHaveLength(72);
    expect(requestHeaders["Content-Type"]).toBe("application/json");
  });
  it("reports premature stream closure instead of pretending research completed", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          new Response(
            'data: {"type":"stage","stage":0,"message":"Starting"}\n\n'
          )
        )
    );
    await expect(
      investigate(input, () => {}, new AbortController().signal)
    ).rejects.toThrow("closed before your report was ready");
  });
  it("surfaces a structured provider error", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          new Response(
            'data: {"type":"error","message":"Provider unavailable"}\n\n'
          )
        )
    );
    await expect(
      investigate(input, () => {}, new AbortController().signal)
    ).rejects.toThrow("Provider unavailable");
  });
  it("surfaces server validation failures with their recovery message", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          new Response(JSON.stringify({ error: "Please provide a question" }), {
            status: 400,
          })
        )
    );
    await expect(api("/history")).rejects.toThrow("Please provide a question");
  });
});

describe("declared page routes", () => {
  it("keeps the route manifest aligned with the app navigation", () => {
    const manifest = JSON.parse(
      readFileSync("client/public/manus-routes.json", "utf8")
    );
    expect(
      manifest.routes.map((route: { path: string }) => route.path)
    ).toEqual(["/", "/history", "/models", "/about"]);
  });
});

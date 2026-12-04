import type {
  BenchmarkResult,
  InvestigationInput,
  InvestigationRecord,
  ProviderStatus,
  ResearchEvent,
} from "@shared/veritas";

function session() {
  let token = localStorage.getItem("veritas-session");
  if (!token) {
    token = crypto.randomUUID() + crypto.randomUUID();
    localStorage.setItem("veritas-session", token);
  }
  return token;
}
export async function api<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const response = await fetch(`/api/veritas${path}`, {
    ...options,
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      "X-Veritas-Session": session(),
      ...options.headers,
    },
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok)
    throw new Error(
      body.error ||
        body.message ||
        "The request could not be completed. Please try again."
    );
  return body as T;
}
export const getProviders = () => api<ProviderStatus>("/providers");
export const getHistory = (offset = 0) =>
  api<InvestigationRecord[]>(`/history?offset=${offset}`);
export const deleteHistory = (id: string) =>
  api<{ success: boolean }>(`/history/${encodeURIComponent(id)}`, {
    method: "DELETE",
  });
export const runBenchmark = (query: string, models: string[]) =>
  api<{ results: BenchmarkResult[] }>("/benchmark", {
    method: "POST",
    body: JSON.stringify({ query, models, confirmed: true }),
  });
export async function investigate(
  input: InvestigationInput,
  onEvent: (event: ResearchEvent) => void,
  signal: AbortSignal
) {
  const response = await fetch("/api/veritas/investigate", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Veritas-Session": session(),
    },
    body: JSON.stringify(input),
    signal,
    credentials: "include",
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(
      body.error ||
        body.message ||
        "Unable to begin this investigation. Please try again."
    );
  }
  if (!response.body)
    throw new Error("Streaming is not available in this browser.");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "",
    completed = false;
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done }).replace(/\r\n/g, "\n");
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop() || "";
      for (const block of blocks) {
        const data = block
          .split("\n")
          .filter(line => line.startsWith("data:"))
          .map(line => line.slice(5).trim())
          .join("\n");
        if (!data || data === "[DONE]") continue;
        let event: ResearchEvent;
        try {
          event = JSON.parse(data);
        } catch {
          continue;
        }
        onEvent(event);
        if (event.type === "result") completed = true;
        if (event.type === "error") throw new Error(event.message);
      }
      if (done) break;
    }
    if (!completed)
      throw new Error(
        "The connection closed before your report was ready. Your question is still here—please try again."
      );
  } finally {
    reader.releaseLock();
  }
}

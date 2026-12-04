import type { ModelInfo } from "@shared/veritas";

export interface CatalogModel {
  id: string;
  name: string;
  provider: string;
  description: string;
  inputPrice?: number;
  outputPrice?: number;
  supportsVision: boolean;
}

export interface TokenUsage {
  promptTokens?: number;
  completionTokens?: number;
}

export interface ChatMessage {
  role: "system" | "user" | "assistant";
  content: string | Array<Record<string, unknown>>;
}

export interface CompletionOptions {
  provider: "managed" | "local";
  model: string;
  messages: ChatMessage[];
  signal: AbortSignal;
  maxOutputTokens: number;
  onDelta?: (text: string) => void;
  stream?: boolean;
}

export interface CompletionResult {
  text: string;
  usage?: TokenUsage;
}

interface RawModel {
  id?: unknown;
  name?: unknown;
  description?: unknown;
  owned_by?: unknown;
  pricing?: Record<string, unknown>;
  capabilities?: Record<string, unknown>;
  architecture?: Record<string, unknown>;
}

let catalogCache: { expiresAt: number; models: CatalogModel[] } | undefined;
const CATALOG_TTL_MS = 30_000;
const DEFAULT_MODEL = "gemini-3.5-flash-lite";

function platformBase(): string | undefined {
  const value = process.env.MANUS_API_URL?.trim().replace(/\/+$/, "");
  return value || undefined;
}

function providerName(id: string, ownedBy?: unknown): string {
  if (/^gemini-/i.test(id)) return "Google";
  if (/^(gpt-|o[1-9])/i.test(id)) return "OpenAI";
  if (/^claude-/i.test(id)) return "Anthropic";
  return typeof ownedBy === "string" && ownedBy ? ownedBy : "Managed";
}

function priceValue(
  pricing: Record<string, unknown> | undefined,
  keys: string[]
): number | undefined {
  if (!pricing) return undefined;
  for (const key of keys) {
    const value = pricing[key];
    if (typeof value === "number" && Number.isFinite(value) && value >= 0)
      return value;
    if (
      typeof value === "string" &&
      value.trim() &&
      Number.isFinite(Number(value))
    )
      return Number(value);
  }
  return undefined;
}

function catalogModel(raw: RawModel): CatalogModel | undefined {
  if (typeof raw.id !== "string" || !raw.id.trim()) return undefined;
  const id = raw.id.trim();
  const description =
    typeof raw.description === "string" ? raw.description : "";
  if (
    /currently unsupported|temporarily unavailable|not available|deprecated|shutdown/i.test(
      description
    )
  )
    return undefined;
  const architecture = raw.architecture ?? {};
  const capabilities = raw.capabilities ?? {};
  const inputModalities = architecture.input_modalities;
  const supportsVision =
    capabilities.supports_vision === true ||
    (Array.isArray(inputModalities) &&
      inputModalities.some(
        value => typeof value === "string" && /image|vision/i.test(value)
      )) ||
    /multimodal/i.test(description);
  return {
    id,
    name: typeof raw.name === "string" && raw.name ? raw.name : id,
    provider: providerName(id, raw.owned_by),
    description,
    inputPrice: priceValue(raw.pricing, [
      "input",
      "prompt",
      "input_per_million",
    ]),
    outputPrice: priceValue(raw.pricing, [
      "output",
      "completion",
      "output_per_million",
    ]),
    supportsVision,
  };
}

export async function getAvailableModels(
  forceRefresh = false
): Promise<CatalogModel[]> {
  if (!forceRefresh && catalogCache && catalogCache.expiresAt > Date.now())
    return catalogCache.models;
  const base = platformBase();
  const key = process.env.MANUS_API_KEY?.trim();
  if (!base || !key) return [];
  const response = await fetch(`${base}/v1/models`, {
    headers: { Authorization: `Bearer ${key}`, Accept: "application/json" },
    signal: AbortSignal.timeout(15_000),
    redirect: "error",
  });
  if (!response.ok)
    throw new Error(`Model catalog request failed (HTTP ${response.status}).`);
  const body = (await response.json()) as {
    data?: unknown;
    error?: { message?: unknown };
  };
  if (body.error) throw new Error("The model catalog returned an error.");
  if (!Array.isArray(body.data))
    throw new Error("The model catalog response was invalid.");
  const models = body.data
    .map(item => catalogModel(item as RawModel))
    .filter((item): item is CatalogModel => Boolean(item));
  catalogCache = { expiresAt: Date.now() + CATALOG_TTL_MS, models };
  return models;
}

export function defaultModel(models: CatalogModel[]): string | undefined {
  const preferred = models.find(model => model.id === DEFAULT_MODEL);
  if (preferred) return preferred.id;
  const lowCost = models.find(model =>
    /low-cost|lowest-cost|cheap/i.test(model.description)
  );
  return lowCost?.id ?? models[0]?.id;
}

export function publicModels(models: CatalogModel[]): ModelInfo[] {
  return models.map(({ id, name, provider, inputPrice, outputPrice }) => ({
    id,
    name,
    provider,
    ...(inputPrice === undefined ? {} : { inputPrice }),
    ...(outputPrice === undefined ? {} : { outputPrice }),
  }));
}

function privateAddress(hostname: string): boolean {
  const host = hostname.toLowerCase().replace(/^\[|\]$/g, "");
  if (
    host === "localhost" ||
    host.endsWith(".localhost") ||
    host.endsWith(".local") ||
    host.endsWith(".internal") ||
    host.endsWith(".lan")
  )
    return true;
  if (
    host === "::1" ||
    host.startsWith("fe80:") ||
    host.startsWith("fc") ||
    host.startsWith("fd")
  )
    return true;
  const match = host.match(/^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/);
  if (!match) return false;
  const parts = match.slice(1).map(Number);
  if (parts.some(part => part < 0 || part > 255)) return false;
  const [a, b] = parts;
  return (
    a === 10 ||
    a === 127 ||
    (a === 169 && b === 254) ||
    (a === 172 && b >= 16 && b <= 31) ||
    (a === 192 && b === 168) ||
    (a === 100 && b >= 64 && b <= 127)
  );
}

export function getLocalConfig(): { url: string; model: string } | undefined {
  const rawUrl = process.env.VERITAS_LOCAL_AI_URL?.trim();
  const model = process.env.VERITAS_LOCAL_MODEL?.trim();
  if (!rawUrl || !model || model.length > 160) return undefined;
  try {
    const url = new URL(rawUrl);
    if (
      !["http:", "https:"].includes(url.protocol) ||
      url.username ||
      url.password ||
      url.search ||
      url.hash ||
      !privateAddress(url.hostname)
    )
      return undefined;
    return { url: url.toString().replace(/\/+$/, ""), model };
  } catch {
    return undefined;
  }
}

function contentText(value: unknown): string {
  if (typeof value === "string") return value;
  if (Array.isArray(value))
    return value
      .map(part => {
        if (
          part &&
          typeof part === "object" &&
          typeof (part as { text?: unknown }).text === "string"
        )
          return (part as { text: string }).text;
        return "";
      })
      .join("");
  return "";
}

function safeError(value: unknown): string {
  let message =
    typeof value === "string"
      ? value
      : "The completion provider returned an error.";
  message = message
    .replace(/Bearer\s+\S+/gi, "Bearer [redacted]")
    .replace(/sk-[A-Za-z0-9_-]+/g, "[redacted]");
  return message.slice(0, 500);
}

function endpointAndHeaders(provider: CompletionOptions["provider"]): {
  url: string;
  headers: Record<string, string>;
} {
  if (provider === "managed") {
    const base = platformBase();
    const key = process.env.MANUS_API_KEY?.trim();
    if (!base || !key)
      throw new Error("Managed AI is not configured on this server.");
    return {
      url: `${base}/v1/chat/completions`,
      headers: { Authorization: `Bearer ${key}` },
    };
  }
  const local = getLocalConfig();
  if (!local)
    throw new Error(
      "A trusted private local AI endpoint and model are not configured."
    );
  return {
    url: `${local.url.replace(/\/v1$/i, "")}/v1/chat/completions`,
    headers: {},
  };
}

function usageFrom(value: unknown): TokenUsage | undefined {
  if (!value || typeof value !== "object") return undefined;
  const usage = value as {
    prompt_tokens?: unknown;
    completion_tokens?: unknown;
  };
  const promptTokens =
    typeof usage.prompt_tokens === "number" ? usage.prompt_tokens : undefined;
  const completionTokens =
    typeof usage.completion_tokens === "number"
      ? usage.completion_tokens
      : undefined;
  if (promptTokens === undefined && completionTokens === undefined)
    return undefined;
  return { promptTokens, completionTokens };
}

function requestBody(options: CompletionOptions) {
  const body: Record<string, unknown> = {
    model: options.model,
    messages: options.messages,
    stream: Boolean(options.stream),
  };
  if (/^gemini-/i.test(options.model))
    body.max_tokens = options.maxOutputTokens;
  else if (/^(gpt-|o[1-9])/i.test(options.model))
    body.max_completion_tokens = options.maxOutputTokens;
  else body.max_tokens = options.maxOutputTokens;
  return body;
}

export async function invokeCompletion(
  options: CompletionOptions
): Promise<CompletionResult> {
  const endpoint = endpointAndHeaders(options.provider);
  const response = await fetch(endpoint.url, {
    method: "POST",
    headers: {
      ...endpoint.headers,
      "Content-Type": "application/json",
      Accept: options.stream ? "text/event-stream" : "application/json",
    },
    body: JSON.stringify(requestBody(options)),
    signal: options.signal,
    redirect: "error",
  });
  if (!response.ok) {
    let message = `Completion provider failed (HTTP ${response.status}).`;
    try {
      const body = (await response.json()) as {
        error?: unknown;
        message?: unknown;
      };
      const error = body.error;
      message = `Completion provider failed (HTTP ${response.status}): ${safeError(typeof error === "string" ? error : ((error as { message?: unknown } | undefined)?.message ?? body.message))}.`;
    } catch {
      /* Keep the status-only error when the upstream body is not JSON. */
    }
    throw new Error(message);
  }

  if (!options.stream) {
    const body = (await response.json()) as {
      error?: unknown;
      choices?: Array<{ message?: { content?: unknown } }>;
      usage?: unknown;
    };
    if (body.error)
      throw new Error(
        safeError(
          typeof body.error === "string"
            ? body.error
            : (body.error as { message?: unknown }).message
        )
      );
    const text = contentText(body.choices?.[0]?.message?.content).trim();
    if (!text) throw new Error("The completion provider returned no text.");
    return { text, usage: usageFrom(body.usage) };
  }

  if (!response.body)
    throw new Error("The completion provider did not return a stream.");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let fullText = "";
  let usage: TokenUsage | undefined;
  const processLine = (line: string) => {
    const trimmed = line.trim();
    if (!trimmed.startsWith("data:")) return false;
    const payload = trimmed.slice(5).trim();
    if (!payload || payload === "[DONE]") return payload === "[DONE]";
    let chunk: {
      error?: unknown;
      choices?: Array<{
        delta?: { content?: unknown };
        message?: { content?: unknown };
      }>;
      usage?: unknown;
    };
    try {
      chunk = JSON.parse(payload) as typeof chunk;
    } catch {
      throw new Error(
        "The completion provider returned a malformed stream event."
      );
    }
    if (chunk.error)
      throw new Error(
        safeError(
          typeof chunk.error === "string"
            ? chunk.error
            : (chunk.error as { message?: unknown }).message
        )
      );
    usage = usageFrom(chunk.usage) ?? usage;
    const delta = contentText(
      chunk.choices?.[0]?.delta?.content ?? chunk.choices?.[0]?.message?.content
    );
    if (delta) {
      fullText += delta;
      options.onDelta?.(delta);
    }
    return false;
  };
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done }).replace(/\r\n/g, "\n");
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";
      for (const line of lines)
        if (processLine(line)) return { text: fullText, usage };
      if (done) {
        if (buffer) processLine(buffer);
        break;
      }
    }
  } finally {
    reader.releaseLock();
  }
  if (!fullText.trim())
    throw new Error("The completion provider returned no streamed text.");
  return { text: fullText, usage };
}

export function isVisionCapable(model: CatalogModel | undefined): boolean {
  return model?.supportsVision === true;
}

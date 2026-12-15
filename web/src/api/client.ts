// Typed access to the gateway. Every type comes from src/api/schema.ts (make types).
import type { components } from "./schema";

type S = components["schemas"];
export type GenerateRequest = S["GenerateRequest"];
export type GenerateResponse = S["GenerateResponse"];
export type PathName = GenerateResponse["path"];
export type PathEvent = S["PathEvent"];
export type TokenEvent = S["TokenEvent"];
export type ErrorEvent = S["ErrorEvent"];
export type Metrics = S["Metrics"];
export type RequestRow = S["RequestRow"];
export type BreakerSnapshot = S["BreakerSnapshot"];
export type Health = S["Health"];
export type Chaos = S["Chaos"];
export type CacheGroup = S["CacheGroup"];
export type BenchSummary = S["BenchSummary"];

export type StreamEvent =
  | { event: "path"; data: PathEvent }
  | { event: "token"; data: TokenEvent }
  | { event: "done"; data: GenerateResponse }
  | { event: "error"; data: ErrorEvent };

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

export async function toApiError(r: Response): Promise<ApiError> {
  const body: unknown = await r.json().catch(() => null);
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (Array.isArray(detail)) {
    // FastAPI request validation (422): a list of field errors.
    const first = detail[0] as { msg?: string; loc?: unknown[] } | undefined;
    return new ApiError(r.status, "invalid_request", `${first?.loc?.at(-1) ?? "request"}: ${first?.msg ?? ""}`);
  }
  const d = detail as { code?: string; message?: string } | undefined;
  return new ApiError(r.status, d?.code ?? `http_${r.status}`, d?.message ?? r.statusText);
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { ...init, headers: { "Content-Type": "application/json" } });
  if (!r.ok) throw await toApiError(r);
  return (r.status === 204 ? undefined : await r.json()) as T;
}

export const api = {
  health: () => request<Health>("/healthz"),
  breaker: () => request<BreakerSnapshot>("/v1/breaker"),
  metrics: (window: string) => request<Metrics>(`/v1/metrics?window=${encodeURIComponent(window)}`),
  requests: (limit: number) => request<RequestRow[]>(`/v1/requests?limit=${limit}`),
  chaos: () => request<Chaos>("/v1/chaos"),
  setChaos: (chaos: Chaos) => request<Chaos>("/v1/chaos", { method: "PUT", body: JSON.stringify(chaos) }),
  cache: () => request<CacheGroup[]>("/v1/cache"),
  deleteEntry: (id: number) => request<void>(`/v1/cache/${id}`, { method: "DELETE" }),
  clearCache: () => request<{ deleted: number }>("/v1/cache", { method: "DELETE" }),
  bench: () => request<BenchSummary>("/v1/bench"),
};

export interface SSEMessage {
  event: string;
  data: string;
}

/** Parses complete SSE blocks out of `buffer`; `rest` is the incomplete tail. */
export function parseSSE(buffer: string): { events: SSEMessage[]; rest: string } {
  // Hold back a final CR: its LF may arrive in the next chunk.
  const held = buffer.endsWith("\r") ? "\r" : "";
  const blocks = buffer
    .slice(0, buffer.length - held.length)
    .replace(/\r\n?/g, "\n")
    .split("\n\n");
  const rest = (blocks.pop() ?? "") + held;
  const events: SSEMessage[] = [];
  for (const block of blocks) {
    let event = "message";
    const data: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith(":")) continue; // comment, e.g. a keep-alive ping
      const colon = line.indexOf(":");
      const field = colon < 0 ? line : line.slice(0, colon);
      const value = colon < 0 ? "" : line.slice(colon + 1).replace(/^ /, "");
      if (field === "event") event = value;
      else if (field === "data") data.push(value);
    }
    if (data.length) events.push({ event, data: data.join("\n") });
  }
  return { events, rest };
}

const STREAM_EVENTS = new Set(["path", "token", "done", "error"]);

/** POST /v1/generate/stream. EventSource cannot POST, so this reads the body stream. */
export async function* streamGenerate(req: GenerateRequest, signal?: AbortSignal): AsyncGenerator<StreamEvent> {
  const r = await fetch("/v1/generate/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(req),
    signal,
  });
  if (!r.ok || !r.body) throw await toApiError(r);
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    const parsed = parseSSE(buffer + value);
    buffer = parsed.rest;
    for (const m of parsed.events) {
      if (STREAM_EVENTS.has(m.event)) yield { event: m.event, data: JSON.parse(m.data) } as StreamEvent;
    }
  }
}

// The BookingDesk agent API (agent/api.py, proxied at /v1/agent in dev). Typed by hand from
// agent/core.py: the agent publishes no OpenAPI types for its events.

export type Domain = "restaurant" | "hotel" | "flight";
export type Fields = Record<string, string>;

export interface Booking {
  domain: Domain;
  intent: string;
  args: Fields;
  confirmation?: string;
}

export interface AgentState {
  domain: Domain | null;
  intents: Record<string, string>;
  slots: Record<string, Fields>;
  avoid?: Record<string, Record<string, string[]>>; // domain -> slot -> values that the user does not want
  borrowed?: Fields; // what the active topic takes from the rest of the trip
  results: Fields[];
  searched: string | null;
  pending: Booking | null;
  bookings: Booking[];
}

/** A page on the site that books: one option, or the same search. */
export interface Link {
  site: string;
  url: string;
}

export interface StepEvent {
  type: "step";
  step: "route" | "extract" | "plan" | "tool" | "book" | "error";
  [key: string]: unknown;
}

export interface ReplyEvent {
  type: "reply";
  text: string;
  state: AgentState;
  link?: Link;
  session_id?: string;
}

export type AgentEvent = StepEvent | ReplyEvent;

export interface Health {
  status: string;
  writer: "gemma" | "rules"; // who answers when there is no search or booking step
  flights: "travelpayouts" | "hasdata" | "link";
  hotels: "hasdata" | "link";
  model: "ok" | "down"; // whether the local model can answer now
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

async function toApiError(r: Response): Promise<ApiError> {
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

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { ...init, headers: { "Content-Type": "application/json" } });
  if (!r.ok) throw await toApiError(r);
  return (r.status === 204 ? undefined : await r.json()) as T;
}

/** Only https links leave the page: the agent checks them too, this is the second check. */
export const isSafe = (url: string) => url.startsWith("https://");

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

/** POST /v1/agent/chat: the steps as they finish, then the reply. */
export async function* streamChat(
  message: string,
  sessionId: string | null,
  signal?: AbortSignal,
): AsyncGenerator<AgentEvent> {
  const r = await fetch("/v1/agent/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message, session_id: sessionId }),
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
      const data: unknown = JSON.parse(m.data);
      if (m.event === "error") {
        const e = data as { code: string; message: string };
        throw new ApiError(500, e.code, e.message);
      }
      if (m.event === "step" || m.event === "reply") yield data as AgentEvent;
    }
  }
}

const post = <T>(path: string, body: unknown) => request<T>(path, { method: "POST", body: JSON.stringify(body) });

export const agentApi = {
  health: () => request<Health>("/healthz"),
  select: (sid: string, index: number) => post<AgentEvent[]>(`/v1/agent/sessions/${sid}/select`, { index }),
  remove: (sid: string) => request<void>(`/v1/agent/sessions/${sid}`, { method: "DELETE" }),
  confirm: (sid: string, accept: boolean) => post<AgentEvent[]>(`/v1/agent/sessions/${sid}/confirm`, { accept }),
};

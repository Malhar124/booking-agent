// BookingDesk agent API (agent/api.py, proxied at /v1/agent). Typed by hand: the agent is a
// separate service and is not in the gateway's OpenAPI file.
import { ApiError, parseSSE, request, toApiError } from "./client";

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
  results: Fields[];
  searched: string | null;
  pending: Booking | null;
  bookings: Booking[];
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
  session_id?: string;
}

export type AgentEvent = StepEvent | ReplyEvent;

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
  select: (sid: string, index: number) => post<AgentEvent[]>(`/v1/agent/sessions/${sid}/select`, { index }),
  confirm: (sid: string, accept: boolean) => post<AgentEvent[]>(`/v1/agent/sessions/${sid}/confirm`, { accept }),
};

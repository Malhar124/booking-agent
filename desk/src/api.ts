// The BookingDesk agent API (agent/api.py, proxied at /v1/agent in dev). Typed by hand from
// agent/core.py: the agent publishes no OpenAPI types for its events.

export type Domain = "hotel" | "flight";
export type Fields = Record<string, string>;

/** One wish of the user, and whether the options shown meet it. */
export interface Check {
  wish: string;
  result: "met" | "not met" | "not checked";
}

export interface AgentState {
  domain: Domain | null;
  intents: Record<string, string>;
  slots: Record<string, Fields>;
  avoid?: Record<string, Record<string, string[]>>; // domain -> slot -> values that the user does not want
  borrowed?: Fields; // what the active topic takes from the rest of the trip
  results: Fields[];
  searched: string | null;
  checks: Check[]; // the wishes, for `results`
}

/** A page on the site that books: one option, or the same search. */
export interface Link {
  site: string;
  url: string;
}

export interface StepEvent {
  type: "step";
  step: "route" | "extract" | "plan" | "tool" | "error";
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
  login?: "off" | "email" | "google"; // whether each user has an account, and how they log in
  login_url?: string; // where the login with Google begins. "": no such login
  planner?: "script" | "classic"; // which page: a whole trip, or one search at a time
  contact?: string; // where a user can write to. "": nowhere
  keep_days?: number; // a trip is deleted this long after its last message
  database?: "sqlite" | "postgres"; // a file of this server, or a database that all servers share
}

/** Whether each user has an account. */
export const hasAccounts = (health: Health | null | undefined) => (health?.login ?? "off") !== "off";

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
  return new ApiError(
    r.status,
    d?.code ?? `http_${r.status}`,
    d?.message ?? "BookingDesk does not work at the moment.",
  );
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

/** Posts `body` and gives each event of the answer. An "error" event is thrown. */
async function* stream(path: string, body: unknown): AsyncGenerator<{ event: string; data: unknown }> {
  const r = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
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
      yield { event: m.event, data };
    }
  }
}

/** POST /v1/agent/chat: the steps as they finish, then the reply. */
export async function* streamChat(message: string, sessionId: string | null): AsyncGenerator<AgentEvent> {
  for await (const { event, data } of stream("/v1/agent/chat", { message, session_id: sessionId }))
    if (event === "step" || event === "reply") yield data as AgentEvent;
}

// --- A whole trip (agent/trip.py, agent/verify.py) ----------------------------------------------

export type Value = string | number | boolean;
export interface Fact {
  value: Value;
  source: string; // "user": the words in `quote`; "edit": changed in the panel
  quote?: string | null;
}
export type Cost = "stop" | "rating" | "wish";
/** COSTS in agent/trip.py: what the agent uses until the user says another value. */
export const COSTS: Record<Cost, number> = { stop: 1000, rating: 1000, wish: 3000 };
type FactName =
  "origin" | "destination" | "date_from" | "date_to" | "nights" | "people" | "budget_inr" | "flight" | "hotel";
/** What the user wants. The agent leaves out, or sends as null, what is not known. */
export type Trip = Partial<Record<FactName, Fact | null>> & {
  must?: Record<string, Fact>;
  avoid?: Record<string, Fact>;
  prefer?: Fact[];
  costs?: Partial<Record<Cost, Fact>>; // what a lack is worth, in rupees
};

export interface Offer {
  kind: "flight" | "hotel";
  option: Fields;
  price: number | null; // flight: all travellers, both ways. hotel: one room, one night
  day: string; // YYYY-MM-DD
  nights: number; // 0: one way
  // Where the price is from. A plan that was saved before the ledger lacks these.
  source?: string;
  seller?: string; // "": not known
  found?: string; // YYYY-MM-DD: the day on which Aviasales got the price
  fetched_at?: string; // ISO, UTC
  fresh_until?: string;
}

export interface Plan {
  lead: string; // the limits that it does not meet
  notes: string[];
  links: Link[];
  flight: Offer | null;
  hotel: Offer | null;
  total: number | null; // with `tax`
  tax?: number | null; // the hotel tax that code added: an estimate. A saved plan can lack it
  label?: string; // "Best overall", "Cheapest"
  others?: Plan[]; // at most two, each with its label
  trades?: string[]; // what one change of the plan costs or saves
  ways?: string[]; // when no plan fits: what would fit
  news?: string; // what the live price is, after the user asked for it
  sellers?: { found: { name: string; price: number | null }[]; back: string; note: string } | null;
  checked?: string[]; // the sources that answered
  unchecked?: string[]; // where the app did not look
  lines?: { text: string; amount: number }[]; // they add up to `total`
  tips?: string[]; // holidays and trains
  checks: Check[];
}

export type RunEvent =
  | { type: "trip"; trip: Trip; trip_id: string; run_id: number }
  | { type: "step"; n: number; done: boolean; text: string }
  | { type: "option"; offer: Offer }
  | { type: "question"; field: string | null; text: string }
  // late: the time ended the search, not the user. open: the plan that shows first
  | { type: "plan"; plan: Plan; stopped: boolean; late?: boolean; open?: number };

export interface TripView {
  trip_id: string;
  trip: Trip;
  runs: { run_id: number; input: string; events: RunEvent[] }[];
  busy?: boolean; // the last run still works: it goes on when its page is closed
}

/** POST /v1/agent/runs. No message: search again for the trip as it is, or ask `about` one plan. */
export async function* streamRun(
  message: string | null,
  tripId: string | null,
  question: { about?: "live" | "sellers"; plan?: number } = {},
): AsyncGenerator<RunEvent> {
  const body = { message, trip_id: tripId, ...question };
  for await (const { data } of stream("/v1/agent/runs", body)) yield data as RunEvent;
}

export interface TripRow {
  trip_id: string;
  trip: Trip;
  updated: string; // ISO, UTC
  said: string; // the message that began it
}

const post = (body?: unknown): RequestInit => ({ method: "POST", body: JSON.stringify(body) });

/** When `hasAccounts`. The links are for `login: "email"` only. The key of the browser is in a cookie that no script can read. */
export const accountApi = {
  me: () => request<{ email: string }>("/v1/agent/me"),
  sendLink: (email: string) => request<void>("/v1/agent/login", post({ email })),
  useLink: (token: string) => request<{ email: string }>("/v1/agent/login/confirm", post({ token })),
  logOut: () => request<void>("/v1/agent/logout", post()),
  logOutEverywhere: () => request<void>("/v1/agent/logout?everywhere=true", post()),
  remove: () => request<void>("/v1/agent/me", { method: "DELETE" }),
  /** The newest first. `before`: the `updated` of the last row, for the next page. */
  trips: (before?: string) =>
    request<{ trips: TripRow[]; more: boolean }>(
      `/v1/agent/trips${before ? `?before=${encodeURIComponent(before)}` : ""}`,
    ),
};

/** A flight that the user bought on any site (agent/bookings.py). */
export interface Booking {
  origin: string;
  destination: string;
  day: string; // YYYY-MM-DD
  time: string; // HH:MM
  back: string | null; // the day of the flight back
  airline: string;
  flight: string | null; // "6E 2341"
  price: number; // all travellers, both ways
  people: number;
  booked_on: string;
  booked_at: string | null;
  direct: boolean; // bought from the airline itself
}
export interface BookingRow {
  id: string;
  booking: Booking;
  guard: { state: "free" | "ask" | "over" | "no" | "left"; text: string }; // the rule of the 48 hours
}
export interface PriceNow {
  text: string;
  offer: Offer | null; // a flight that costs less than the ticket
  steps: string[]; // how to change to it
}

export const bookingApi = {
  list: () => request<{ bookings: BookingRow[] }>("/v1/agent/bookings"),
  /** null: the text does not say it. */
  read: (text: string) => request<Partial<Booking> & { left?: true | null }>("/v1/agent/bookings/read", post({ text })),
  save: (booking: Booking) => request<BookingRow>("/v1/agent/bookings", post(booking)),
  /** `live` costs credits. */
  price: (id: string, live: boolean) => request<PriceNow>(`/v1/agent/bookings/${id}/price`, post({ live })),
  remove: (id: string) => request<void>(`/v1/agent/bookings/${id}`, { method: "DELETE" }),
  /** The address of the calendar file. */
  calendar: (id: string) => `/v1/agent/bookings/${id}/calendar`,
};

export const agentApi = {
  health: () => request<Health>("/healthz"),
  trip: (id: string) => request<TripView>(`/v1/agent/trips/${id}`),
  change: (id: string, field: string, value: Value | string[] | null) =>
    request<TripView>(`/v1/agent/trips/${id}`, { method: "PATCH", body: JSON.stringify({ field, value }) }),
  stop: (run: number) => request<void>(`/v1/agent/runs/${run}/stop`, { method: "POST" }),
  remove: (sid: string) => request<void>(`/v1/agent/sessions/${sid}`, { method: "DELETE" }),
};

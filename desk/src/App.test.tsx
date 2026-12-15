import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AgentState } from "./api";
import App from "./App";

const SID = "a".repeat(32);
const HEALTH = { status: "ok", planner: "rules", flights: "link", hotels: "link" };
const EMPTY: AgentState = {
  domain: "restaurant",
  intents: {},
  slots: {},
  results: [],
  searched: null,
  pending: null,
  bookings: [],
};
const OPTION = { restaurant_name: "Il Forno", city: "San Jose", cuisine: "Italian" };
const ARGS = { restaurant_name: "Il Forno", city: "San Jose", time: "7 pm" };
const PENDING = { domain: "restaurant", intent: "ReserveRestaurant", args: ARGS } as const;
const SEARCHED = { results: [OPTION], searched: "FindRestaurants", intents: { restaurant: "FindRestaurants" } };
const FLIGHT = {
  airlines: "United Airlines",
  outbound_departure_time: "07:05",
  number_stops: "0",
  price: "120 USD",
  link: "https://www.aviasales.com/search/NYC0503CHI1?t=UA1",
  site: "Aviasales",
};

function sse(events: [string, unknown][]): Response {
  const text = events.map(([e, d]) => `event: ${e}\r\ndata: ${JSON.stringify(d)}\r\n\r\n`).join("");
  return new Response(text, { headers: { "Content-Type": "text/event-stream" } });
}
const json = (body: unknown) => new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
const reply = (text: string, state: Partial<AgentState>, extra = {}) => ({
  type: "reply",
  text,
  state: { ...EMPTY, ...state },
  session_id: SID,
  ...extra,
});

/** Answers /healthz itself; every other call takes the next answer. */
function stubFetch(...answers: Response[]) {
  const fetch = vi.fn((url: string) => Promise.resolve(url === "/healthz" ? json(HEALTH) : answers.shift()!));
  vi.stubGlobal("fetch", fetch);
  return () => fetch.mock.calls.filter(([url]) => url !== "/healthz") as unknown as [string, RequestInit][];
}

async function say(text: string) {
  await userEvent.type(screen.getByLabelText("Message"), text);
  await userEvent.click(screen.getByRole("button", { name: "Send" }));
}

afterEach(() => vi.unstubAllGlobals());

describe("App", () => {
  it("shows each step, then books a sample restaurant only after the user confirms", async () => {
    const calls = stubFetch(
      sse([
        ["step", { type: "step", step: "route", domain: "restaurant", path: "local", latency_ms: 1650 }],
        ["step", { type: "step", step: "extract", values: { city: "San Jose" }, dropped: { date: "today" } }],
        ["step", { type: "step", step: "plan", by: "rules", error: "no_key", tool: "FindRestaurants" }],
        ["step", { type: "step", step: "tool", intent: "FindRestaurants", args: {}, found: 1 }],
        ["reply", reply("I found these options:\n1. Il Forno: cuisine Italian\nChoose one to book it.", SEARCHED)],
      ]),
      json([reply("Please confirm.", { results: [OPTION], pending: PENDING })]),
      json([
        reply("Booked. Your confirmation number is BD-ABC123.", {
          bookings: [{ ...PENDING, confirmation: "BD-ABC123" }],
        }),
      ]),
    );
    render(<App />);

    await say("Italian in San Jose");
    expect(await screen.findByText("I found 1 restaurant. Choose one to book it.")).toBeInTheDocument();
    const trace = screen.getByText("How this answer was made").closest("details")!;
    expect(within(trace).getByText("by the local model")).toBeInTheDocument();
    expect(within(trace).getByText(/Dropped, not in the message: date: today/)).toBeInTheDocument();
    expect(within(trace).getByText(/Rules \(Gemma: no_key\)/)).toBeInTheDocument();
    expect(screen.getByText(/Sample restaurants from the SGD dataset/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Choose Il Forno" }));
    const card = await screen.findByRole("region", { name: "Confirm this booking" });
    expect(within(card).getByText("7 pm")).toBeInTheDocument();
    expect(JSON.parse(String(calls()[1]![1].body))).toEqual({ index: 0 });

    await userEvent.click(within(card).getByRole("button", { name: "Confirm booking" }));
    expect(await screen.findByText(/BD-ABC123\./)).toBeInTheDocument();
    const [url, init] = calls()[2]!;
    expect(url).toBe(`/v1/agent/sessions/${SID}/confirm`);
    expect(JSON.parse(String(init.body))).toEqual({ accept: true });
    expect(screen.queryByRole("region", { name: "Confirm this booking" })).not.toBeInTheDocument();
  });

  it("opens a flight on the site that sells it, in a new tab, with no in-app booking", async () => {
    const flights = { results: [FLIGHT], searched: "SearchOnewayFlight", intents: { flight: "SearchOnewayFlight" } };
    const search = { site: "Aviasales", url: "https://www.aviasales.com/search/NYC0503CHI1" };
    stubFetch(
      sse([
        ["step", { type: "step", step: "tool", intent: "SearchOnewayFlight", args: {}, found: 1 }],
        ["reply", reply("I found these options:", { ...flights, domain: "flight" }, { link: search })],
      ]),
    );
    render(<App />);
    await say("Flights from New York to Chicago on March 5th");

    const ticket = await screen.findByRole("article", { name: "United Airlines" });
    expect(within(ticket).getByText("Nonstop")).toBeInTheDocument();
    const open = within(ticket).getByRole("link", { name: /^Open on Aviasales: United Airlines/ });
    expect(open).toHaveAttribute("href", FLIGHT.link);
    expect(open).toHaveAttribute("target", "_blank");
    expect(open).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.queryByRole("button", { name: /Choose/ })).not.toBeInTheDocument();
    const conversation = screen.getByRole("list", { name: "Conversation" });
    expect(within(conversation).getByRole("link", { name: /^See more on Aviasales/ })).toHaveAttribute(
      "href",
      search.url,
    );
    expect(screen.getByText(/found in the last 48 hours/)).toBeInTheDocument();
  });

  it("hides the options once the user has moved on from the search", async () => {
    const chosen = { ...SEARCHED, intents: { restaurant: "ReserveRestaurant" } };
    stubFetch(sse([["reply", reply("What time?", chosen)]]));
    render(<App />);
    await say("book Il Forno");
    expect(await screen.findByText("What time?")).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Options" })).not.toBeInTheDocument();
  });

  it("explains a failed turn", async () => {
    stubFetch(sse([["error", { code: "agent_error", message: "The agent failed on this message." }]]));
    render(<App />);
    await say("hi");
    expect(await screen.findByRole("alert")).toHaveTextContent("The agent failed on this message.");
    expect(screen.getByLabelText("Message")).toHaveValue("hi"); // ready to send again
    expect(screen.getByRole("button", { name: "Send" })).toBeEnabled(); // not stuck in a busy state
  });

  it("says which searches have live prices", async () => {
    stubFetch();
    render(<App />);
    const status = await screen.findByRole("region", { name: "Live prices" });
    expect(within(status).getByText("a search on Aviasales")).toBeInTheDocument();
    expect(within(status).getByText("a search on Booking.com")).toBeInTheDocument();
  });

  it("asks for a missing detail in plain words and takes a pressed answer", async () => {
    const missing = { type: "step", step: "tool", intent: "ReserveRestaurant", missing: ["time"] };
    const slots = { restaurant: { restaurant_name: "Il Forno", city: "San Jose" } };
    const asking = { slots, intents: { restaurant: "ReserveRestaurant" } };
    const calls = stubFetch(
      sse([
        ["step", missing],
        ["reply", reply("Please tell me the time for the reservation or to find availability.", asking)],
      ]),
      sse([["reply", reply("Please confirm.", { pending: PENDING })]]),
    );
    render(<App />);
    await say("book Il Forno in San Jose");
    expect(await screen.findByText("What time should the table be for?")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "7 pm" }));
    expect(await screen.findByRole("region", { name: "Confirm this booking" })).toBeInTheDocument();
    expect(JSON.parse(String(calls()[1]![1].body))).toEqual({ message: "7 pm", session_id: SID });
  });

  it("starts a new session on a new request", async () => {
    const calls = stubFetch(sse([["reply", reply("Hello.", {})]]), sse([["reply", reply("Hello.", {})]]));
    render(<App />);
    await say("hi");
    await userEvent.click(await screen.findByRole("button", { name: "New request" }));
    expect(screen.getByRole("list", { name: "Examples" })).toBeInTheDocument();
    await say("hi");
    await screen.findByText("Hello.");
    expect(JSON.parse(String(calls()[1]![1].body)).session_id).toBeNull();
  });

  it("shows an error that arrives while the opening transition still waits", async () => {
    stubFetch(new Response("{}", { status: 502, statusText: "Bad Gateway" }));
    vi.stubGlobal("matchMedia", () => ({ matches: false }));
    const later = (update: () => void) => ({
      updateCallbackDone: new Promise((r) => setTimeout(r, 50)).then(update), // the browser calls it on a later frame
    });
    Object.assign(document, { startViewTransition: later });
    try {
      render(<App />);
      await say("hi");
      expect(await screen.findByRole("alert")).toBeInTheDocument();
      expect(screen.queryByText("Reading your message")).not.toBeInTheDocument();
    } finally {
      Reflect.deleteProperty(document, "startViewTransition");
    }
  });
});

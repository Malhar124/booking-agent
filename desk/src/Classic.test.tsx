import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AgentState } from "./api";
import { Classic } from "./Classic";
import { useHealth } from "./Start";

const App = () => <Classic health={useHealth()} />;

const SID = "a".repeat(32);
const HEALTH = { status: "ok", writer: "rules", flights: "link", hotels: "link", currency: "INR", model: "ok" };
const EMPTY: AgentState = {
  domain: null,
  intents: {},
  slots: {},
  results: [],
  searched: null,
  checks: [],
};
const HOTEL = { hotel_name: "Inn", price_per_night: "\u20b94,500", link: "https://a.example/", site: "a.example" };
const SEARCHED = {
  domain: "hotel",
  results: [HOTEL],
  searched: "SearchHotel",
  intents: { hotel: "SearchHotel" },
} satisfies Partial<AgentState>;
const SEARCH_STEP: [string, unknown] = [
  "step",
  { type: "step", step: "tool", intent: "SearchHotel", args: {}, found: 1 },
];
const FLIGHT = {
  airlines: "United Airlines",
  outbound_departure_time: "07:05",
  number_stops: "0",
  price: "120 USD",
  link: "https://www.aviasales.com/search/NYC0503CHI1?t=UA1",
  site: "Aviasales",
};
const CHEAPER = {
  airlines: "Delta",
  outbound_departure_time: "09:40",
  number_stops: "1",
  price: "96 USD",
  link: "https://www.aviasales.com/search/NYC0503CHI1?t=DL1",
  site: "Aviasales",
};
const SEARCH = { site: "Aviasales", url: "https://www.aviasales.com/search/NYC0503CHI1" };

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

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  Reflect.deleteProperty(Element.prototype, "scrollIntoView"); // jsdom has none
});

describe("App", () => {
  it("shows each step, and closes the list when the user goes on", async () => {
    const scrolled: Element[] = [];
    Element.prototype.scrollIntoView = function () {
      scrolled.push(this);
      return Promise.resolve(); // as Chrome does: an effect must not give this to React
    };
    stubFetch(
      sse([
        ["step", { type: "step", step: "route", domain: "hotel", path: "local", latency_ms: 1650 }],
        ["step", { type: "step", step: "extract", values: { destination: "Goa" }, dropped: { date: "today" } }],
        ["step", { type: "step", step: "plan", by: "rules", error: "not needed", tool: "SearchHotel" }],
        ["step", { type: "step", step: "tool", intent: "SearchHotel", args: {}, found: 1 }],
        ["reply", reply("I found these options:\n1. Inn: price per night\nOpen one on its site to book it.", SEARCHED)],
      ]),
      sse([["reply", reply("Is there anything else?", { domain: "hotel" })]]),
    );
    render(<App />);

    await say("A hotel in Goa");
    expect(await screen.findByText("I found 1 hotel. Open one on its site to book it.")).toBeInTheDocument();
    const trace = screen.getByText("How this answer was made").closest("details")!;
    expect(within(trace).getByText("by the local model")).toBeInTheDocument();
    expect(within(trace).getByText(/Dropped, not in the message: date: today/)).toBeInTheDocument();
    expect(within(trace).getByText("Rules chose SearchHotel")).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Options" })).toBeInTheDocument();

    await say("thanks");
    await screen.findByText(/anything else/);
    const conversation = screen.getByRole("list", { name: "Conversation" });
    expect(within(conversation).getByText("Inn")).toHaveClass("text-small"); // the closed list: its names
    expect(scrolled.at(-1)).toHaveTextContent("thanks"); // a turn starts at the top
  });

  it("says in words which wishes are met, and the ones to read first come first", async () => {
    const checks: AgentState["checks"] = [
      { wish: "Wi-Fi", result: "met" },
      { wish: "quiet", result: "not checked" },
      { wish: "a price of at most \u20b94,000", result: "not met" },
    ];
    const text =
      "I found these options:\n1. Inn: price per night\nI could not check: quiet.\nOpen one on its site to book it.";
    stubFetch(
      sse([SEARCH_STEP, ["reply", reply(text, { ...SEARCHED, checks })]]),
      sse([["reply", reply("Is there anything else?", { ...SEARCHED, checks, searched: null })]]),
    );
    render(<App />);
    await say("A quiet hotel in Goa with Wi-Fi, under 4000");
    const wishes = await screen.findByRole("list", { name: "Your wishes" });
    expect(
      within(wishes)
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual(["a price of at most \u20b94,000Not met", "quietNot checked", "Wi-FiMet"]);
    expect(screen.queryByText(/I could not check/)).not.toBeInTheDocument(); // said once, in the list

    await say("thanks");
    await screen.findByText(/anything else/);
    expect(screen.queryByRole("list", { name: "Your wishes" })).not.toBeInTheDocument();
    expect(screen.getByText(/I could not check: quiet/)).toBeVisible(); // a closed list keeps the note
  });

  it("keeps what the agent could not check and what it changed, also when the list is closed", async () => {
    const hotel = { hotel_name: "Inn", price_per_night: "$110", link: "https://a.example/", site: "a.example" };
    const state = {
      domain: "hotel",
      results: [hotel],
      searched: "SearchHotel",
      intents: { hotel: "SearchHotel" },
      slots: { hotel: { number_of_days: "2", max_price: "9000" } },
      avoid: { hotel: { star_rating: ["2"] } },
      borrowed: { destination: "Rome", check_in_date: "May 1st" },
    } as const;
    const text = [
      "From your trip: Rome, May 1st.",
      "Nothing fits all your wishes. I searched without the price limit.",
      "I found these options:",
      "1. Inn: price per night $110",
      "I could not check: quiet.",
      "Open one on its site to book it.",
    ].join("\n");
    stubFetch(
      sse([
        ["step", { type: "step", step: "tool", intent: "SearchHotel", args: {}, found: 1 }],
        ["reply", reply(text, { ...state, results: [hotel] } as unknown as Partial<AgentState>)],
      ]),
      sse([["reply", reply("Is there anything else I can help you with?", { domain: "flight" })]]),
    );
    render(<App />);
    await say("And a hotel, 2 nights, under $90");
    const answer = await screen.findByText(/I found 1 hotel\. Open one on its site to book it\./);
    expect(answer).toHaveTextContent("I searched without the price limit.");
    expect(answer).toHaveTextContent("I could not check: quiet.");
    expect(answer).not.toHaveTextContent("1. Inn");
    expect(screen.getByRole("button", { name: "Change City: Rome" })).toBeVisible(); // from the flight
    expect(screen.getByRole("button", { name: "Change Price limit: \u20b99,000" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Change Stars: Not 2" })).toBeVisible();
    expect(screen.queryByRole("group", { name: "Quick answers" })).not.toBeInTheDocument();

    await say("thanks");
    await screen.findByText(/anything else/);
    expect(answer).toHaveTextContent("I could not check: quiet.");
    expect(answer).not.toHaveTextContent("Open one on its site");
  });

  it("does not say to try again when the messages of the day are used", async () => {
    const detail = { code: "daily_limit", message: "You sent 100 messages today. Come back tomorrow." };
    stubFetch(new Response(JSON.stringify({ detail }), { status: 429 }));
    render(<App />);
    await say("A hotel in Rome");
    expect(await screen.findByText(detail.message)).toBeVisible();
  });

  it("selects the cheapest flight, and opens the selected one on the site that sells it", async () => {
    const flights = {
      results: [FLIGHT, CHEAPER],
      searched: "SearchOnewayFlight",
      intents: { flight: "SearchOnewayFlight" },
    };
    stubFetch(
      sse([
        ["step", { type: "step", step: "tool", intent: "SearchOnewayFlight", args: {}, found: 2 }],
        ["reply", reply("I found these options:", { ...flights, domain: "flight" }, { link: SEARCH })],
      ]),
    );
    render(<App />);
    await say("Flights from New York to Chicago on March 5th");

    const delta = await screen.findByRole("radio", { name: /Delta/ });
    expect(delta).toBeChecked();
    const open = () => screen.getByRole("link", { name: /^Open on Aviasales/ });
    expect(open()).toHaveAttribute("href", CHEAPER.link);
    expect(open()).toHaveAttribute("target", "_blank");
    expect(open()).toHaveAttribute("rel", "noopener noreferrer");
    expect(open()).toHaveClass("bg-white");

    delta.focus();
    await userEvent.keyboard("{ArrowUp}");
    expect(screen.getByRole("radio", { name: /United Airlines/ })).toBeChecked();
    expect(open()).toHaveAttribute("href", FLIGHT.link);
    expect(open().previousSibling).toHaveTextContent("Selected: United Airlines, 120 USD"); // on a phone the row can be out of view
    expect(open()).toHaveAccessibleName("Open on Aviasales: United Airlines, opens in a new tab");

    expect(screen.getByText("Nonstop")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Choose/ })).not.toBeInTheDocument();
    const conversation = screen.getByRole("list", { name: "Conversation" });
    expect(within(conversation).getByRole("link", { name: /^See more on Aviasales/ })).toHaveAttribute(
      "href",
      SEARCH.url,
    );
    expect(screen.getByText(/found in the last 48 hours/)).toBeInTheDocument();
  });

  it("names Google Flights as the source of its prices", async () => {
    const google = { ...FLIGHT, link: "https://www.google.com/travel/flights/search?tfs=a", site: "Google Flights" };
    const flights = { results: [google], searched: "SearchOnewayFlight", intents: { flight: "SearchOnewayFlight" } };
    stubFetch(
      sse([
        ["step", { type: "step", step: "tool", intent: "SearchOnewayFlight", args: {}, found: 1 }],
        ["reply", reply("I found these options:", { ...flights, domain: "flight" })],
      ]),
    );
    render(<App />);
    await say("a flight from New York to Chicago");
    expect(await screen.findByRole("link", { name: /^Open on Google Flights/ })).toHaveAttribute("href", google.link);
    expect(screen.getByText("Prices from Google Flights. The site shows the price now.")).toBeInTheDocument();
    expect(screen.queryByText(/found in the last 48 hours/)).not.toBeInTheDocument();
  });

  it("gives one solid key to the booking site when nothing was found", async () => {
    const none = {
      domain: "flight",
      searched: "SearchOnewayFlight",
      intents: { flight: "SearchOnewayFlight" },
    } as const;
    const calls = stubFetch(
      sse([
        ["step", { type: "step", step: "tool", intent: "SearchOnewayFlight", args: {}, found: 0 }],
        ["reply", reply("Live flight prices are off. Search it on Aviasales.", none, { link: SEARCH })],
      ]),
    );
    render(<App />);
    await say("Flights from New York to Chicago on March 5th");
    const site = await screen.findByRole("link", { name: /^Open on Aviasales/ });
    const send = screen.getByRole("button", { name: "Send" });
    expect(site).toHaveClass("bg-white");
    expect(send).not.toHaveClass("bg-white");

    await userEvent.click(send); // Send is never disabled: an empty box gets the cursor
    expect(screen.getByLabelText("Message")).toHaveFocus();
    expect(calls()).toHaveLength(1);
    await userEvent.type(screen.getByLabelText("Message"), "and back on the 9th");
    expect(send).toHaveClass("bg-white");
    expect(site).not.toHaveClass("bg-white");
  });

  it("hides the options once the user has moved on from the search", async () => {
    const chosen = { ...SEARCHED, intents: { hotel: "ReserveHotel" } } as const;
    stubFetch(sse([["reply", reply("How many rooms?", chosen)]]));
    render(<App />);
    await say("book the Inn");
    expect(await screen.findByText("How many rooms?")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Options" })).not.toBeInTheDocument();
  });

  it("explains a failed turn", async () => {
    stubFetch(sse([["error", { code: "agent_error", message: "The agent failed on this message." }]]));
    render(<App />);
    await say("hi");
    expect(await screen.findByRole("alert")).toHaveTextContent("The agent failed on this message.");
    expect(screen.getByLabelText("Message")).toHaveValue("hi"); // ready to send again
    expect(screen.getByRole("button", { name: "Send" })).toBeEnabled(); // not stuck in a busy state
  });

  it("shows the trip on the map as soon as the details are read, and changes one from a press", async () => {
    const slots = { flight: { origin_city: "Delhi", destination_city: "Goa" } };
    const { readable, writable } = new TransformStream<Uint8Array, Uint8Array>();
    const out = writable.getWriter();
    const put = (event: string, data: unknown) =>
      out.write(new TextEncoder().encode(`event: ${event}\r\ndata: ${JSON.stringify(data)}\r\n\r\n`));
    stubFetch(new Response(readable, { headers: { "Content-Type": "text/event-stream" } }));
    render(<App />);
    expect(screen.getByRole("img", { name: "Map of the world" })).toBeInTheDocument();
    await say("Delhi to Goa");
    void put("step", { type: "step", step: "route", domain: "flight" });
    void put("step", { type: "step", step: "extract", values: slots.flight, dropped: {} });
    expect(await screen.findByRole("img", { name: "Map: Delhi to Goa" })).toBeInTheDocument(); // before the reply
    void put("reply", reply("When?", { domain: "flight", slots, intents: { flight: "SearchOnewayFlight" } }));
    void out.close();
    await screen.findByText("When?");
    await userEvent.click(screen.getByRole("button", { name: "Change To: Goa" }));
    const box = screen.getByLabelText("Message");
    expect(box).toHaveValue("Fly to ");
    expect(box).toHaveFocus();
    await userEvent.click(screen.getByRole("button", { name: "Change From: Delhi" }));
    expect(box).toHaveValue("Leave from "); // nothing typed yet: the new start replaces the old one
    await userEvent.type(box, "Pune");
    await userEvent.click(screen.getByRole("button", { name: "Change To: Goa" }));
    expect(box).toHaveValue("Leave from Pune"); // typed text stays
  });

  it("keeps the place of a pressed example on the map until the details are read", async () => {
    let answer = (_: Response) => {};
    const fetch = (url: string) =>
      url === "/healthz" ? Promise.resolve(json(HEALTH)) : new Promise<Response>((done) => (answer = done));
    vi.stubGlobal("fetch", vi.fn(fetch));
    render(<App />);
    await userEvent.click(screen.getByRole("button", { name: /^Flights from Delhi/ }));
    expect(screen.getByText("Your request")).toBeInTheDocument(); // the agent has read nothing
    expect(screen.getByRole("img", { name: "Map: Delhi to Goa" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "New request" })).toBeDisabled();
    answer(sse([["reply", reply("Hello.", { domain: null })]]));
    await screen.findByText("Hello.");
    expect(screen.getByRole("img", { name: "Map of the world" })).toBeInTheDocument(); // the agent found no city
  });

  it("shows the name of the message box, and no text that looks typed", () => {
    stubFetch();
    render(<App />);
    expect(screen.getByText("Message")).toBeVisible();
    expect(screen.getByLabelText("Message")).not.toHaveAttribute("placeholder");
  });

  it("says which searches have live prices", async () => {
    stubFetch();
    render(<App />);
    const status = await screen.findByRole("region", { name: "Live prices" });
    expect(within(status).getByText("a search on Aviasales")).toBeInTheDocument();
    expect(within(status).getByText("a search on Booking.com")).toBeInTheDocument();
  });

  it("asks for a missing detail in plain words and takes a pressed answer", async () => {
    const missing = { type: "step", step: "tool", intent: "SearchHotel", missing: ["number_of_days"] };
    const asking = {
      domain: "hotel",
      slots: { hotel: { destination: "Goa", check_in_date: "March 10th" } },
      intents: SEARCHED.intents,
    } as const;
    const calls = stubFetch(
      sse([
        ["step", missing],
        ["reply", reply("Please tell me the number of days for the reservation.", asking)],
      ]),
      sse([SEARCH_STEP, ["reply", reply("I found these options:", SEARCHED)]]),
    );
    render(<App />);
    await say("a hotel in Goa");
    expect(await screen.findByText("How many nights?")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).not.toHaveClass("bg-white"); // the answers are equal
    await userEvent.click(screen.getByRole("button", { name: "3 nights" }));
    expect(await screen.findByRole("group", { name: "Options" })).toBeInTheDocument();
    expect(JSON.parse(String(calls()[1]![1].body))).toEqual({ message: "3 days", session_id: SID });
  });

  it("says that the language model is loading until it is ready", async () => {
    vi.useFakeTimers();
    const answers = [{ ...HEALTH, model: "down" }, new TypeError("down"), HEALTH];
    const fetch = vi.fn(() => {
      const a = answers.shift()!;
      return a instanceof Error ? Promise.reject(a) : Promise.resolve(json(a));
    });
    vi.stubGlobal("fetch", fetch);
    render(<App />);
    const loading = () => screen.queryByText(/The language model is loading/);
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(loading()).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(3000));
    expect(screen.getByText(/The agent is not reachable/)).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(3000));
    expect(loading()).not.toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Live prices" })).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(60_000));
    expect(fetch).toHaveBeenCalledTimes(3); // ready: no more questions
  });

  it("deletes the conversation after the user agrees", async () => {
    const calls = stubFetch(
      sse([["reply", reply("Hello.", {})]]),
      new Response(null, { status: 204 }),
      sse([["reply", reply("Hello again.", {})]]),
    );
    const agree = vi.fn(() => false);
    vi.stubGlobal("confirm", agree);
    render(<App />);
    await say("hi");
    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    expect(calls()).toHaveLength(1); // the user said no
    expect(screen.getByText("Hello.")).toBeInTheDocument();

    agree.mockReturnValue(true);
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(await screen.findByRole("list", { name: "Examples" })).toBeInTheDocument();
    expect(calls()[1]).toEqual([`/v1/agent/sessions/${SID}`, expect.objectContaining({ method: "DELETE" })]);
    await say("hi");
    await screen.findByText("Hello again.");
    expect(JSON.parse(String(calls()[2]![1].body)).session_id).toBeNull();
  });

  it("keeps the conversation on the page when it could not be deleted", async () => {
    stubFetch(sse([["reply", reply("Hello.", {})]]), new Response("", { status: 500 }));
    vi.stubGlobal("confirm", () => true);
    render(<App />);
    await say("hi");
    await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The conversation was not deleted.");
    expect(screen.getByText("Hello.")).toBeInTheDocument();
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
});

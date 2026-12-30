import { act, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import type { Fact, Plan, Trip } from "./api";

const TID = "b".repeat(32);
const HEALTH = {
  status: "ok",
  flights: "travelpayouts",
  hotels: "link",
  model: "ok",
  planner: "script",
};
const fact = (value: Fact["value"]): Fact => ({ value, source: "user", quote: String(value) });
const TRIP: Trip = {
  origin: fact("Delhi"),
  destination: fact("Goa"),
  date_from: fact("2027-01-01"),
  date_to: fact("2027-01-31"),
  nights: fact(3),
  people: fact(2),
  flight: fact(true),
  hotel: fact(true),
  must: { max_stops: fact(0) },
  avoid: {},
  prefer: [fact("near the beach")],
};
const FLIGHT = {
  kind: "flight" as const,
  option: {
    airlines: "IndiGo",
    outbound_departure_time: "19:55",
    origin_airport: "DEL",
    destination_airport: "GOI",
    number_stops: "0",
    price: "₹8,005 for 1 adult",
    link: "https://www.aviasales.com/search/DEL1401GOI17012",
    site: "Aviasales",
  },
  price: 16010,
  day: "2027-01-14",
  nights: 3,
};
const HOTEL = {
  kind: "hotel" as const,
  option: {
    hotel_name: "Sea Inn",
    price_per_night: "₹3,000 before taxes",
    rating: "4.2",
    link: "https://inn.example/",
    site: "inn.example",
  },
  price: 3000,
  day: "2027-01-14",
  nights: 3,
};
const PLAN: Plan = {
  lead: "",
  notes: [],
  links: [],
  flight: FLIGHT,
  hotel: HOTEL,
  total: 25010,
  checks: [
    { wish: "nonstop", result: "met" },
    { wish: "near the beach", result: "not checked" },
  ],
};
const begin = (trip = TRIP) => ({ type: "trip", trip, trip_id: TID, run_id: 7 });
const step = (text: string, done = true, n = 1) => ({ type: "step", n, done, text });
const done = (plan: Partial<Plan> = {}, stopped = false, open = 0) => ({
  type: "plan",
  plan: { ...PLAN, ...plan },
  stopped,
  open,
});

const block = (e: { type: string }) => `event: ${e.type}\r\ndata: ${JSON.stringify(e)}\r\n\r\n`;
const sse = (...events: { type: string }[]) => new Response(events.map(block).join(""));
const json = (body: unknown, status = 200) => new Response(status === 204 ? null : JSON.stringify(body), { status });
const refuse = (status: number, code: string, message: string) => json({ detail: { code, message } }, status);

let kept: unknown[] = []; // the trips that the agent has from before
const ITSELF: Record<string, () => Response> = {
  "/healthz": () => json(HEALTH),
  "/v1/agent/trips": () => json({ trips: kept }),
  "/v1/agent/bookings": () => json({ bookings: [] }),
};

/** Answers the calls in ITSELF; every other call takes the next answer. */
function stubFetch(...answers: (Response | Promise<Response>)[]) {
  const fetch = vi.fn((url: string) => Promise.resolve(ITSELF[url]?.() ?? answers.shift()!));
  vi.stubGlobal("fetch", fetch);
  return () =>
    (fetch.mock.calls as unknown as [string, RequestInit | undefined][])
      .filter(([url]) => !(url in ITSELF))
      .map(([url, init]) => [init?.method ?? "GET", url, init?.body ? JSON.parse(String(init.body)) : undefined]);
}

async function say(text: string) {
  await userEvent.type(await screen.findByLabelText("Message"), text);
  await userEvent.click(screen.getByRole("button", { name: "Send" }));
}

afterEach(() => {
  vi.unstubAllGlobals();
  sessionStorage.clear();
  kept = [];
});

describe("Desk", () => {
  it("shows the plan as one ticket, with the total, the checks and a link for each part", async () => {
    const calls = stubFetch(sse(begin(), step("Compared 31 days."), done()));
    render(<App />);
    await say("Delhi to Goa in January");
    expect(await screen.findByRole("heading", { name: "Delhi to Goa" })).toBeVisible();
    const flight = screen.getByRole("region", { name: "Flight" });
    expect(flight).toHaveTextContent("January 14th to January 17th");
    expect(flight).toHaveTextContent("₹16,010for 2 travellers, both ways");
    expect(within(flight).getByRole("link")).toHaveAttribute("href", FLIGHT.option.link);
    expect(screen.getByRole("region", { name: "Hotel" })).toHaveTextContent("₹3,000a night, before taxes");
    expect(screen.getByText("₹25,010")).toBeVisible();
    expect(screen.getByRole("list", { name: "Your wishes" })).toHaveTextContent("near the beachNot checked");
    expect(screen.getByText("Compared 31 days.")).toBeInTheDocument();
    expect(calls()).toEqual([["POST", "/v1/agent/runs", { message: "Delhi to Goa in January", trip_id: null }]]);
  });

  it("shows the hotel tax in the total, and the tips", async () => {
    stubFetch(sse(begin(), done({ total: 25460, tax: 450, tips: ["January 26th is a holiday: Republic Day."] })));
    render(<App />);
    await say("Delhi to Goa in January");
    expect(await screen.findByText("with about ₹450 hotel tax")).toBeVisible();
    expect(screen.queryByText("before the taxes of the hotel")).toBeNull();
    expect(screen.getByText("January 26th is a holiday: Republic Day.")).toBeVisible();
  });

  const dated = (fresh_until: string) => ({
    ...FLIGHT,
    source: "Aviasales",
    seller: "Kupi.com",
    found: "2026-12-26",
    fetched_at: "2026-12-27T08:00:00+00:00",
    fresh_until,
  });

  it("says where each price is from, and how the total is calculated", async () => {
    const lines = [
      { text: "Flight, 2 travellers", amount: 16010 },
      { text: "Hotel, ₹3,000 x 3 nights", amount: 9000 },
    ];
    stubFetch(sse(begin(), done({ flight: dated(new Date(Date.now() + 3_600_000).toISOString()), lines })));
    render(<App />);
    await say("Delhi to Goa");
    const flight = await screen.findByRole("region", { name: "Flight" });
    expect(flight).toHaveTextContent(/Price from Aviasales, seller Kupi.com, found on December 26th, read on /);
    const sum = screen.getByRole("table", { name: "How the total is calculated" });
    expect(sum).toHaveTextContent("Flight, 2 travellers₹16,010Hotel, ₹3,000 x 3 nights₹9,000Total₹25,010");
    expect(screen.getByText("Why this plan")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Check again" })).toBeNull();
  });

  it("shows three plans, and opens the one that the user picks", async () => {
    const cheap = { ...PLAN, label: "Cheapest", total: 21000, hotel: { ...HOTEL, price: 1500 } };
    const trades = ["Leave on Tuesday January 12th and save ₹3,200."];
    stubFetch(sse(begin(), done({ label: "Best overall and fastest", others: [cheap], trades })));
    render(<App />);
    await say("Delhi to Goa");
    const plans = await screen.findByRole("group", { name: "Plans" });
    expect(within(plans).getByRole("button", { pressed: true })).toHaveTextContent("Best overall and fastest₹25,010");
    expect(screen.getByRole("region", { name: "With one change" })).toHaveTextContent("save ₹3,200");
    await userEvent.click(within(plans).getByRole("button", { name: /Cheapest/ }));
    expect(screen.getByRole("region", { name: "Hotel" })).toHaveTextContent("₹1,500");
    expect(screen.queryByRole("region", { name: "With one change" })).toBeNull();
  });

  it("compares again with what matters to the user", async () => {
    const calls = stubFetch(
      sse(begin(), done({ label: "Best overall", others: [{ ...PLAN, label: "Cheapest" }] })),
      json({ trip_id: TID, trip: TRIP, runs: [] }),
      sse(begin(), done()),
    );
    render(<App />);
    await say("Delhi to Goa");
    await userEvent.click(await screen.findByText("What matters to you"));
    const stop = screen.getByRole("slider", { name: /One stop less/ });
    expect(stop).toHaveValue("1000");
    expect(screen.queryByRole("button", { name: "Compare again" })).toBeNull();
    fireEvent.change(stop, { target: { value: "2500" } });
    await userEvent.click(screen.getByRole("button", { name: "Compare again" }));
    expect(calls().slice(1)).toEqual([
      ["PATCH", `/v1/agent/trips/${TID}`, { field: "cost_stop", value: 2500 }],
      ["POST", "/v1/agent/runs", { message: null, trip_id: TID }],
    ]);
  });

  it("says what would fit when no plan does", async () => {
    stubFetch(sse(begin(), done({ lead: "No plan that I found fits.", ways: ["A total of ₹42,300."] })));
    render(<App />);
    await say("Delhi to Goa");
    expect(await screen.findByRole("region", { name: "What would fit" })).toHaveTextContent("A total of ₹42,300.");
  });

  it("asks for the live price of the open plan, and says what it costs", async () => {
    const flight = { ...FLIGHT, source: "Aviasales" };
    const live = { ...FLIGHT, source: "Google Flights", price: 17000 };
    const other = { ...PLAN, flight, label: "Cheapest", total: 21000 };
    const news = "IndiGo at 19:55 on January 14th costs ₹17,000 now.";
    const calls = stubFetch(
      sse(begin(), done({ flight, label: "Best overall", others: [other] })),
      sse(begin(), done({ news, label: "Best overall", others: [{ ...other, flight: live }] }, false, 1)),
    );
    render(<App />);
    await say("Delhi to Goa");
    await userEvent.click(await screen.findByRole("button", { name: /Cheapest/ }));
    expect(screen.getByText("This uses 1 paid search.")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Check live price" }));
    expect(await screen.findByText(news)).toBeVisible();
    expect(screen.getByText("Check the live price")).toBeVisible();
    expect(screen.getByRole("button", { pressed: true })).toHaveTextContent("Cheapest");
    expect(calls()[1]).toEqual(["POST", "/v1/agent/runs", { message: null, trip_id: TID, about: "live", plan: 1 }]);
    expect(screen.getByRole("button", { name: "Other sellers" })).toBeVisible();
  });

  it("shows the sellers, and the sources that were and were not checked", async () => {
    const sellers = {
      note: "2 sellers found.",
      back: "",
      found: [
        { name: "MakeMyTrip", price: 16010 },
        { name: "IndiGo", price: null },
      ],
    };
    const flight = { ...FLIGHT, source: "Google Flights" };
    stubFetch(
      sse(begin(), done({ flight, sellers, checked: ["Aviasales", "Google Hotels"], unchecked: ["MakeMyTrip"] })),
    );
    render(<App />);
    await say("Delhi to Goa");
    expect(await screen.findByRole("region", { name: "Sellers" })).toHaveTextContent(
      "2 sellers found.MakeMyTrip₹16,010IndiGoPrice not given",
    );
    expect(screen.queryByRole("button", { name: "Other sellers" })).toBeNull();
    expect(screen.getByRole("region", { name: "Sources" })).toHaveTextContent(
      "Checked: Aviasales, Google Hotels. Not checked: MakeMyTrip.",
    );
  });

  it("shows a plan that has no link, and says where to look", async () => {
    stubFetch(sse(begin(), done({ flight: { ...FLIGHT, option: { ...FLIGHT.option, link: "" } } })));
    render(<App />);
    await say("Delhi to Goa");
    expect(await screen.findByText("Search for this flight on the airline site.")).toBeVisible();
  });

  it("marks an expired price, and one tap searches again", async () => {
    const calls = stubFetch(
      sse(begin(), done({ hotel: null, flight: dated("2020-01-01T00:00:00+00:00") })),
      sse(begin(), done({ flight: dated(new Date(Date.now() + 3_600_000).toISOString()) })),
    );
    render(<App />);
    await say("Delhi to Goa");
    expect(await screen.findByText("This price has expired.")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Check again" }));
    expect(await screen.findByRole("region", { name: "Hotel" })).toBeVisible();
    expect(screen.queryByText("This price has expired.")).toBeNull();
    expect(calls()[1]).toEqual(["POST", "/v1/agent/runs", { message: null, trip_id: TID }]);
  });

  it("changes a detail with a control, with no message, and searches again", async () => {
    const changed = { ...TRIP, nights: { value: 5, source: "edit" } };
    const calls = stubFetch(
      sse(begin(), done()),
      json({ trip_id: TID, trip: changed, runs: [] }),
      sse(begin(changed), done({ total: 31010 })),
    );
    render(<App />);
    await say("Delhi to Goa");
    const nights = await screen.findByRole("button", { name: "Change Nights: 3" });
    await userEvent.click(nights);
    const input = screen.getByRole("spinbutton", { name: "Nights" });
    expect(input).toHaveFocus();
    await userEvent.clear(input);
    await userEvent.type(input, "5{Enter}");
    expect(await screen.findByText("₹31,010")).toBeVisible();
    expect(screen.getByRole("button", { name: "Change Nights: 5" })).toHaveFocus();
    expect(calls().slice(1)).toEqual([
      ["PATCH", `/v1/agent/trips/${TID}`, { field: "nights", value: 5 }],
      ["POST", "/v1/agent/runs", { message: null, trip_id: TID }],
    ]);
  });

  it("removes a limit, and changes what it looks for", async () => {
    const view = json({ trip_id: TID, trip: TRIP, runs: [] });
    const calls = stubFetch(
      sse(begin(), done()),
      view,
      sse(begin(), done()),
      view.clone(),
      view.clone(),
      sse(begin(), done()),
    );
    render(<App />);
    await say("Delhi to Goa");
    await userEvent.click(await screen.findByRole("button", { name: "Change Stops: Nonstop" }));
    await userEvent.click(screen.getByRole("button", { name: "Remove" }));
    await userEvent.click(await screen.findByRole("button", { name: "Change Looking for: Flight and hotel" }));
    await userEvent.selectOptions(screen.getByRole("combobox"), "Hotel");
    await userEvent.click(screen.getByRole("button", { name: "Save and search" }));
    const sent = calls().filter(([method]) => method === "PATCH");
    expect(sent.map(([, , body]) => body)).toEqual([
      { field: "max_stops", value: null },
      { field: "hotel", value: true },
      { field: "flight", value: null },
    ]);
  });

  it("keeps the editor open with the reason when the agent refuses a value", async () => {
    stubFetch(sse(begin(), done()), refuse(422, "refused", "I do not know a city with the name Atlantis."));
    render(<App />);
    await say("Delhi to Goa");
    await userEvent.click(await screen.findByRole("button", { name: "Change To: Goa" }));
    await userEvent.clear(screen.getByRole("textbox", { name: "City" }));
    await userEvent.type(screen.getByRole("textbox", { name: "City" }), "Atlantis{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("I do not know a city with the name Atlantis.");
    expect(screen.getByRole("textbox", { name: "City" })).toHaveValue("Atlantis");
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("shows the steps and a first flight while it searches, and Stop ends the run", async () => {
    const text = new TextEncoder();
    let out!: ReadableStreamDefaultController<Uint8Array>;
    const body = new ReadableStream<Uint8Array>({ start: (c) => void (out = c) });
    const calls = stubFetch(Promise.resolve(new Response(body)), json(null, 204));
    render(<App />);
    await say("Delhi to Goa");
    const send = (e: { type: string }) => act(async () => out.enqueue(text.encode(block(e))));
    await send(begin());
    await send({ type: "option", offer: FLIGHT } as { type: string });
    await send(step("Searching hotels in Goa", false, 2));
    expect(screen.getByText("Searching hotels in Goa")).toBeVisible();
    expect(screen.getByRole("region", { name: "Flight" })).toHaveTextContent("IndiGo");
    await userEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(calls().at(-1)).toEqual(["POST", "/v1/agent/runs/7/stop", undefined]);
    await act(async () => {
      out.enqueue(
        text.encode(block(done({ hotel: null, total: null, lead: "No plan that I found has a hotel." }, true))),
      );
      out.close();
    });
    expect(await screen.findByText("You stopped the search. This is what I had.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
  });

  it("asks one question, and a quick answer sends it", async () => {
    const question = { type: "question", field: "nights", text: "How many nights do you stay?" };
    const calls = stubFetch(sse(begin(), question), sse(begin(), done()));
    render(<App />);
    await say("Goa with a hotel");
    await userEvent.click(await screen.findByRole("button", { name: "3 nights" }));
    expect(await screen.findByRole("region", { name: "Hotel" })).toBeVisible();
    expect(calls()[1]![2]).toEqual({ message: "3 nights", trip_id: TID });
  });

  it("shows the same trip after a reload", async () => {
    sessionStorage.setItem("bookingdesk-trip", TID);
    const runs = [{ run_id: 7, input: "Delhi to Goa", events: [begin(), step("Compared 31 days."), done()] }];
    stubFetch(json({ trip_id: TID, trip: TRIP, runs }));
    render(<App />);
    expect(await screen.findByText("₹25,010")).toBeVisible();
    expect(screen.getByText("Delhi to Goa", { selector: "p" })).toBeVisible();
  });

  it("opens a trip of before, also in a new tab", async () => {
    kept = [{ trip_id: TID, trip: TRIP, updated: "2026-12-26" }];
    const runs = [{ run_id: 7, input: "Delhi to Goa", events: [begin(), done()] }];
    const calls = stubFetch(json({ trip_id: TID, trip: TRIP, busy: false, runs }));
    render(<App />);
    const list = await screen.findByRole("list", { name: "Your trips" });
    expect(screen.queryByText(/Logged in as/)).toBeNull();
    await userEvent.click(within(list).getByRole("button", { name: /Delhi to Goa/ }));
    expect(await screen.findByText("₹25,010")).toBeVisible();
    expect(calls()).toEqual([["GET", `/v1/agent/trips/${TID}`, undefined]]);
    expect(sessionStorage.getItem("bookingdesk-trip")).toBe(TID);
  });

  it("shows a prompt on the map only while the mouse or the keyboard is on it", async () => {
    stubFetch();
    render(<App />);
    const [first, second] = within(await screen.findByRole("list", { name: "Examples" })).getAllByRole("button");
    const map = () => screen.getByRole("img").getAttribute("aria-label");
    expect(map()).toBe("Map of the world");
    await userEvent.hover(first!);
    expect(map()).toBe("Map: Delhi to Goa");
    await userEvent.hover(second!);
    expect(map()).toBe("Map: Mumbai to Goa");
    await userEvent.unhover(second!);
    expect(map()).toBe("Map of the world");
    act(() => first!.focus());
    expect(map()).toBe("Map: Delhi to Goa");
    act(() => second!.focus());
    expect(map()).toBe("Map: Mumbai to Goa");
    act(() => second!.blur());
    expect(map()).toBe("Map of the world");
  });

  it("keeps a pressed prompt on the map while the agent reads it", async () => {
    const calls = stubFetch(new Promise<Response>(() => {}));
    render(<App />);
    const list = await screen.findByRole("list", { name: "Examples" });
    await userEvent.click(within(list).getAllByRole("button")[0]!);
    expect(await screen.findByText("Reading your message")).toBeVisible();
    expect(calls()).toHaveLength(1);
    expect(screen.getByRole("img")).toHaveAccessibleName("Map: Delhi to Goa");
  });

  it("shows no list when there is no trip of before", async () => {
    stubFetch();
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Where to?" })).toBeVisible();
    expect(screen.queryByText("Your trips")).toBeNull();
  });

  it("tells a user what to do when there is no connection", async () => {
    vi.stubGlobal("fetch", () => Promise.reject(new TypeError("no network")));
    render(<App />);
    expect(await screen.findByText(/Check your connection/)).toBeVisible();
    expect(document.body).not.toHaveTextContent("make dev");
    expect(screen.queryByText(/did not load/)).toBeNull(); // one message is enough
  });

  it("follows a search that goes on after a reload, and Stop still ends it", async () => {
    sessionStorage.setItem("bookingdesk-trip", TID);
    const view = (busy: boolean, ...events: { type: string }[]) =>
      json({
        trip_id: TID,
        trip: TRIP,
        busy,
        runs: [{ run_id: 7, input: "Delhi to Goa", events: [begin(), ...events] }],
      });
    const compared = step("Compared 31 days.");
    const calls = stubFetch(
      view(true, compared),
      json(null, 204),
      view(true, compared, step("Found 9 hotels.", true, 2)),
      view(false, compared, step("Found 9 hotels.", true, 2), done()),
    );
    render(<App />);
    expect(await screen.findByText("Compared 31 days.")).toBeVisible();
    expect(screen.queryByText(/stopped before/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Stop" }));
    expect(calls().at(-1)).toEqual(["POST", "/v1/agent/runs/7/stop", undefined]);
    expect(await screen.findByText("Found 9 hotels.", {}, { timeout: 4000 })).toBeVisible();
    expect(await screen.findByText("₹25,010", {}, { timeout: 4000 })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Stop" })).toBeNull();
    expect(calls()).toHaveLength(4); // it asks no more
  }, 10_000);

  it("keeps the new message when the old trip comes late", async () => {
    sessionStorage.setItem("bookingdesk-trip", TID);
    let old!: (r: Response) => void;
    const runs = [{ run_id: 3, input: "Pune to Kochi", events: [begin(), done()] }];
    const text = new TextEncoder();
    let out!: ReadableStreamDefaultController<Uint8Array>;
    const body = new ReadableStream<Uint8Array>({ start: (c) => void (out = c) });
    stubFetch(new Promise<Response>((r) => (old = r)), Promise.resolve(new Response(body)));
    render(<App />);
    await say("Delhi to Goa");
    await act(async () => old(json({ trip_id: TID, trip: TRIP, busy: false, runs })));
    expect(screen.queryByText("Pune to Kochi")).toBeNull();
    await act(async () => {
      for (const e of [begin(), done()]) out.enqueue(text.encode(block(e)));
      out.close();
    });
    expect(await screen.findByText("₹25,010")).toBeVisible();
    expect(screen.getByText("Delhi to Goa", { selector: "p" })).toBeVisible();
  });

  it("says that a search had no answer, and one tap searches again", async () => {
    sessionStorage.setItem("bookingdesk-trip", TID);
    const runs = [{ run_id: 7, input: "Delhi to Goa", events: [begin(), step("Compared 31 days.")] }];
    const calls = stubFetch(json({ trip_id: TID, trip: TRIP, busy: false, runs }), sse(begin(), done()));
    render(<App />);
    expect(await screen.findByText("This search stopped before it had an answer.")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Search again" }));
    expect(await screen.findByText("₹25,010")).toBeVisible();
    expect(screen.queryByText(/stopped before/)).toBeNull();
    expect(calls().at(-1)).toEqual(["POST", "/v1/agent/runs", { message: null, trip_id: TID }]);
  });

  it("gives a way back to the plan when a message has nothing to search", async () => {
    const no = { type: "question", field: null, text: "I do not know a city with the name Coorg." };
    const calls = stubFetch(sse(begin(), done()), sse(begin(), no), sse(begin(), done()));
    render(<App />);
    await say("Delhi to Goa");
    await screen.findByText("₹25,010");
    await say("fly to Coorg");
    expect(await screen.findByText(no.text)).toBeVisible();
    expect(screen.queryByText(/stopped before/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Search again" }));
    expect(await screen.findByText("₹25,010")).toBeVisible();
    expect(calls().at(-1)).toEqual(["POST", "/v1/agent/runs", { message: null, trip_id: TID }]);
  });

  it("does the same when the answer ends with no plan", async () => {
    stubFetch(sse(begin(), step("Compared 31 days.")));
    render(<App />);
    await say("Delhi to Goa");
    expect(await screen.findByText("This search stopped before it had an answer.")).toBeVisible();
  });

  it("says that the time ended a search, not the user", async () => {
    stubFetch(sse(begin(), { ...done({}, true), late: true } as { type: string }));
    render(<App />);
    await say("Delhi to Goa");
    expect(await screen.findByText("The search took too long. This is what I had.")).toBeVisible();
    expect(screen.queryByText(/You stopped/)).toBeNull();
  });

  it("gives the search on the site for a part with no price", async () => {
    const link = { site: "Booking.com", url: "https://www.booking.com/searchresults.html?ss=Goa" };
    stubFetch(sse(begin(), done({ flight: null, hotel: null, total: null, links: [link], lead: "", notes: ["Off."] })));
    render(<App />);
    await say("Hotel in Goa");
    expect(await screen.findByText("I found nothing for this trip.")).toBeVisible();
    expect(screen.getByRole("link", { name: /Open on Booking.com/ })).toHaveAttribute("href", link.url);
  });

  it("starts a new trip when the agent has lost the old one", async () => {
    const calls = stubFetch(sse(begin(), done()), refuse(404, "trip_not_found", "no such trip"), sse(begin(), done()));
    render(<App />);
    await say("Delhi to Goa");
    await screen.findByText("₹25,010");
    await say("for 4 nights");
    expect(await screen.findByRole("alert")).toHaveTextContent("The agent has not kept this trip.");
    expect(screen.getByLabelText("Message")).toHaveValue("for 4 nights");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(calls().at(-1)![2]).toEqual({ message: "for 4 nights", trip_id: null });
  });
});

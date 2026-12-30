import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { ApiError, type Booking, type BookingRow, type Offer } from "./api";
import { pdfText } from "./pdf";
import { isoDay } from "./Trip";

vi.mock("./pdf", () => ({ pdfText: vi.fn() })); // the real one needs a browser: e2e/bookings.spec.ts

const HEALTH = { status: "ok", flights: "link", hotels: "link", model: "ok", planner: "script", keep_days: 30 };
const TICKET: Booking = {
  origin: "New Delhi",
  destination: "Goa",
  day: "2027-01-18",
  time: "07:05",
  back: null,
  airline: "IndiGo",
  flight: "6E 2341",
  price: 6150,
  people: 1,
  booked_on: "2026-12-16",
  booked_at: "14:30",
  direct: true,
};
const NOTHING = Object.fromEntries(Object.keys(TICKET).map((k) => [k, null]));
const row = (more: Partial<Booking> = {}, state: BookingRow["guard"]["state"] = "free"): BookingRow => ({
  id: "a".repeat(32),
  booking: { ...TICKET, ...more },
  guard: { state, text: `The rule says ${state}.` },
});
const ID = `/v1/agent/bookings/${"a".repeat(32)}`;
const offer: Offer = {
  kind: "flight",
  option: { airlines: "IndiGo", link: "https://www.google.com/travel", site: "Google Flights" },
  price: 5400,
  day: "2027-01-18",
  nights: 0,
};
const json = (body: unknown, status = 200) => new Response(status === 204 ? null : JSON.stringify(body), { status });

/** The answers for each "METHOD /path", in order. The last one stays. A call that is not here fails. */
function agent(answers: Record<string, (() => Response)[]>) {
  const calls: { call: string; body: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const call = `${init?.method ?? "GET"} ${url}`;
      calls.push({ call, body: init?.body ? JSON.parse(String(init.body)) : undefined });
      const list = { "GET /healthz": [() => json(HEALTH)], ...answers }[call];
      if (!list) return Promise.reject(new Error(call));
      return Promise.resolve((list.length > 1 ? list.shift()! : list[0]!)());
    }),
  );
  return calls;
}
const list =
  (...bookings: BookingRow[]) =>
  () =>
    json({ bookings });
const field = (name: string) => screen.getByLabelText<HTMLInputElement>(name);

beforeEach(() => history.replaceState(null, "", "/#bookings"));
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  history.replaceState(null, "", "/");
});

it("reads a pasted ticket, lets the user check it, and saves it", async () => {
  const calls = agent({
    "GET /v1/agent/bookings": [list(), list(row())],
    "POST /v1/agent/bookings/read": [() => json({ ...TICKET, price: null, direct: null })],
    "POST /v1/agent/bookings": [() => json(row(), 201)],
  });
  render(<App />);
  await userEvent.type(await screen.findByLabelText("Text of your ticket"), "6E 2341");
  await userEvent.click(screen.getByRole("button", { name: "Read the text" }));
  expect(await screen.findByRole("heading", { name: "Check your ticket" })).toHaveFocus();
  expect(screen.getByText(/Compare each field with your ticket/)).toBeVisible();
  expect([field("From").value, field("Day of the flight").value, field("Leaves at").value]).toEqual([
    "New Delhi",
    "2027-01-18",
    "07:05",
  ]);
  expect(field("Paid for all, in ₹").value).toBe(""); // not read, so not guessed
  expect(field("Bought from").value).toBe("");

  await userEvent.type(field("Paid for all, in ₹"), "6150");
  await userEvent.selectOptions(field("Bought from"), "airline");
  await userEvent.click(screen.getByRole("button", { name: "Save booking" }));
  const saved = await screen.findByRole("listitem", { name: "New Delhi to Goa" });
  expect(calls.find((c) => c.call === "POST /v1/agent/bookings")?.body).toEqual(TICKET);
  expect(saved).toHaveTextContent("January 18th at 07:05");
  expect(saved).toHaveTextContent("The rule says free.");
  await waitFor(() => expect(screen.getByRole("heading", { name: "Your flights" })).toHaveFocus());
  expect(screen.queryByRole("button", { name: "Save booking" })).toBeNull();
});

it("reads a PDF ticket as soon as it is chosen", async () => {
  vi.mocked(pdfText).mockResolvedValueOnce("the text of the file");
  const calls = agent({
    "GET /v1/agent/bookings": [list()],
    "POST /v1/agent/bookings/read": [() => json(TICKET)],
  });
  render(<App />);
  const ticket = new File(["%PDF-1.7"], "ticket.pdf", { type: "application/pdf" });
  await userEvent.upload(await screen.findByLabelText("PDF ticket"), ticket);
  expect(await screen.findByRole("heading", { name: "Check your ticket" })).toHaveFocus();
  expect(field("Leaves at").value).toBe("07:05");
  expect(vi.mocked(pdfText)).toHaveBeenCalledWith(ticket);
  expect(calls.at(-1)?.body).toEqual({ text: "the text of the file" }); // and not the file
});

it("says why it cannot read a file, and lets the user try another way", async () => {
  vi.mocked(pdfText).mockRejectedValueOnce(new ApiError(0, "file", "I cannot open this file."));
  agent({ "GET /v1/agent/bookings": [list()] });
  render(<App />);
  await userEvent.upload(
    await screen.findByLabelText("PDF ticket"),
    new File(["x"], "x.pdf", { type: "application/pdf" }),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent("I cannot open this file.");
  expect(screen.getByRole("button", { name: "Choose the PDF ticket" })).toBeEnabled();
  await userEvent.click(screen.getByRole("button", { name: "Fill it in myself" }));
  expect(field("From").value).toBe("");
});

it("says at once that the flight of a ticket has left", async () => {
  vi.mocked(pdfText).mockResolvedValueOnce("an old ticket");
  agent({
    "GET /v1/agent/bookings": [list()],
    "POST /v1/agent/bookings/read": [() => json({ ...TICKET, day: "2026-12-07", left: true })],
  });
  render(<App />);
  await userEvent.upload(
    await screen.findByLabelText("PDF ticket"),
    new File(["%PDF"], "old.pdf", { type: "application/pdf" }),
  );
  expect(await screen.findByText(/^This flight has already left/)).toBeVisible();
  expect(screen.queryByText(/^This is what I could read/)).toBeNull();
});

it("says that a text has nothing to read, and does not say it to a user who types", async () => {
  agent({ "GET /v1/agent/bookings": [list()], "POST /v1/agent/bookings/read": [() => json(NOTHING)] });
  render(<App />);
  await userEvent.type(await screen.findByLabelText(/^Text of your ticket/), "hello");
  await userEvent.click(screen.getByRole("button", { name: "Read the text" }));
  expect(await screen.findByText(/I could read nothing/)).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Start again" }));
  expect(screen.getByLabelText(/^Text of your ticket/)).toHaveValue("hello");
  await userEvent.click(screen.getByRole("button", { name: "Fill it in myself" }));
  expect(screen.queryByText(/I could read nothing/)).toBeNull();
});

it("keeps what the user typed when the server refuses the ticket", async () => {
  const refused = () => json({ detail: { code: "refused", message: "This flight has already left." } }, 422);
  const calls = agent({
    "GET /v1/agent/bookings": [list()],
    "POST /v1/agent/bookings/read": [() => json({ ...TICKET, direct: false, flight: null })],
    "POST /v1/agent/bookings": [refused],
  });
  render(<App />);
  await userEvent.type(await screen.findByLabelText(/^Text of your ticket/), "x");
  await userEvent.click(screen.getByRole("button", { name: "Read the text" }));
  await userEvent.type(await screen.findByLabelText("Flight number, if known"), "6e-77");
  await userEvent.click(screen.getByRole("button", { name: "Save booking" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("This flight has already left.");
  expect(field("From").value).toBe("New Delhi");
  expect(calls.at(-1)?.body).toMatchObject({ flight: "6E 77", direct: false }); // a travel site was in the text
});

it("compares the price for free first, and pays only after a press", async () => {
  const price = `POST ${ID}/price`;
  const steps = ["Open the new ticket.", "Look for the refund.", "Then buy the new ticket first."];
  const calls = agent({
    "GET /v1/agent/bookings": [list(row())],
    [price]: [
      () => json({ text: "There is no recent price.", offer: null, steps: [] }),
      () => json({ text: "Your flight costs ₹5,400 now.", offer, steps }),
    ],
  });
  render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: "Compare with the price now" }));
  expect(await screen.findByText("There is no recent price.")).toBeVisible();
  expect(screen.queryByRole("heading", { name: "Before you change" })).toBeNull();
  expect(screen.getByText("This uses 1 paid search.")).toBeVisible();
  await userEvent.click(screen.getByRole("button", { name: "Check live price" }));
  expect(await screen.findByText("Your flight costs ₹5,400 now.")).toBeVisible();
  expect(calls.filter((c) => c.call === price).map((c) => c.body)).toEqual([{ live: false }, { live: true }]);
  const how = screen.getAllByRole("listitem").map((li) => li.textContent);
  expect(how.slice(-3)).toEqual(steps);
  expect(screen.getByRole("link", { name: /^Open on Google Flights/ })).toBeVisible();
  expect(screen.queryByRole("button", { name: "Check live price" })).toBeNull();
});

it("gives a calendar file, and deletes a booking only after a yes", async () => {
  const calls = agent({
    "GET /v1/agent/bookings": [list(row()), list()],
    [`DELETE ${ID}`]: [() => json(null, 204)],
  });
  const ask = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
  render(<App />);
  expect(await screen.findByRole("link", { name: "Add to calendar" })).toHaveAttribute("href", `${ID}/calendar`);
  const remove = screen.getByRole("button", { name: "Delete New Delhi to Goa" });
  await userEvent.click(remove);
  expect(calls.some((c) => c.call.startsWith("DELETE"))).toBe(false);
  await userEvent.click(remove);
  expect(ask).toHaveBeenLastCalledWith(expect.stringContaining("Your ticket at the airline stays as it is."));
  expect(await screen.findByRole("heading", { name: "No bookings yet" })).toHaveFocus();
});

it("offers nothing to do for a flight that has left", async () => {
  agent({ "GET /v1/agent/bookings": [list(row({}, "left"))] });
  render(<App />);
  const item = await screen.findByRole("listitem", { name: "New Delhi to Goa" });
  expect(within(item).getAllByRole("button")).toHaveLength(1); // Delete
  expect(within(item).queryByRole("link")).toBeNull();
});

it("says why a list, a text or a price did not come", async () => {
  agent({
    "GET /v1/agent/bookings": [list(row())],
    [`POST ${ID}/price`]: [
      () => json({ detail: { code: "daily_limit", message: "You sent 100 messages today." } }, 429),
    ],
  });
  render(<App />);
  await userEvent.click(await screen.findByRole("button", { name: "Compare with the price now" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("You sent 100 messages today.");
  expect(screen.getByRole("button", { name: "Compare with the price now" })).toBeEnabled(); // try again
});

it("does not show the form over a list that did not load", async () => {
  agent({});
  render(<App />);
  expect(await screen.findByRole("alert")).toHaveTextContent("Your bookings did not load. Reload the page.");
  expect(screen.queryByLabelText(/^Text of your ticket/)).toBeNull();
});

it("is one press away from the first screen, and says who sees the list", async () => {
  history.replaceState(null, "", "/");
  agent({ "GET /v1/agent/bookings": [list()], "GET /v1/agent/trips": [() => json({ trips: [], more: false })] });
  render(<App />);
  await userEvent.click(await screen.findByRole("link", { name: "Bookings" }));
  expect(await screen.findByRole("heading", { level: 2, name: "Bookings" })).toHaveFocus();
  expect(screen.getByText(/Everyone who can open this page sees the same bookings/)).toBeVisible();
  await userEvent.click(screen.getByRole("link", { name: "Back" }));
  expect(await screen.findByRole("heading", { name: "Where to?" })).toBeVisible();
});

describe("on the first screen", () => {
  const NO_TRIPS = { "GET /v1/agent/trips": [() => json({ trips: [], more: false })] };
  const to = (destination: string, more: Partial<Booking> = {}, state: BookingRow["guard"]["state"] = "no") => ({
    ...row({ destination, ...more }, state),
    id: destination,
  });
  beforeEach(() => history.replaceState(null, "", "/"));

  it("shows a saved flight over the examples, and opens the bookings", async () => {
    agent({ ...NO_TRIPS, "GET /v1/agent/bookings": [list(to("Goa", { back: "2027-01-21" }))] });
    render(<App />);
    const mine = await screen.findByRole("list", { name: "Your bookings" });
    expect(mine).toHaveTextContent("New Delhi to Goa");
    expect(mine).toHaveTextContent("January 18th at 07:05, back on January 21st");
    expect(mine).toHaveTextContent("IndiGo 6E 2341");
    const examples = screen.getByRole("list", { name: "Examples" });
    expect(mine.compareDocumentPosition(examples)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    await userEvent.click(within(mine).getByRole("link"));
    expect(await screen.findByRole("heading", { level: 2, name: "Bookings" })).toHaveFocus();
  });

  it("leaves out a trip that is over, and keeps one with a flight back to come", async () => {
    const left = [
      to("Pune", { day: isoDay(-9) }, "left"),
      to("Agra", { day: isoDay(-9), back: isoDay(-2) }, "left"),
      to("Kochi", { day: isoDay(-2), back: isoDay(0) }, "left"),
    ];
    agent({ ...NO_TRIPS, "GET /v1/agent/bookings": [list(to("Goa"), ...left)] });
    render(<App />);
    const mine = await screen.findByRole("list", { name: "Your bookings" });
    expect(within(mine).getAllByRole("listitem")).toHaveLength(2);
    expect(mine).toHaveTextContent(/New Delhi to Goa.*New Delhi to Kochi/);
    expect(screen.queryByRole("link", { name: "All bookings" })).toBeNull();
  });

  it("shows the next three of many", async () => {
    agent({ ...NO_TRIPS, "GET /v1/agent/bookings": [list(to("Goa"), to("Pune"), to("Kochi"), to("Agra"))] });
    render(<App />);
    const mine = await screen.findByRole("list", { name: "Your bookings" });
    expect(within(mine).getAllByRole("listitem")).toHaveLength(3);
    expect(mine).not.toHaveTextContent("Agra");
    expect(screen.getByRole("link", { name: "All bookings" })).toHaveAttribute("href", "#bookings");
  });

  it("has no empty part for a user with no bookings", async () => {
    agent({ ...NO_TRIPS, "GET /v1/agent/bookings": [list()] });
    render(<App />);
    expect(await screen.findByRole("list", { name: "Examples" })).toBeVisible();
    expect(screen.queryByText("Your bookings")).toBeNull();
  });

  it("says that the bookings did not load, and still shows the examples", async () => {
    agent(NO_TRIPS);
    render(<App />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Your bookings did not load. Reload the page.");
    expect(screen.getByRole("list", { name: "Examples" })).toBeVisible();
  });

  it("shows the examples together with the flights, so that they do not move under a finger", async () => {
    let answer = (_: Response) => {};
    agent({ ...NO_TRIPS });
    const others = fetch;
    vi.stubGlobal("fetch", (url: string, init?: RequestInit) =>
      url === "/v1/agent/bookings" ? new Promise<Response>((done) => (answer = done)) : others(url, init),
    );
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Where to?" })).toBeVisible();
    expect(screen.getByLabelText("Message")).toBeVisible(); // the user can type at once
    expect(screen.queryByRole("list", { name: "Examples" })).toBeNull();
    answer(list(to("Goa"))());
    expect(await screen.findByRole("list", { name: "Examples" })).toBeVisible();
    expect(screen.getByRole("list", { name: "Your bookings" })).toBeVisible();
  });
});

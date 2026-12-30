import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import App from "./App";
import { isoDay } from "./Trip";

const HEALTH = { status: "ok", flights: "link", hotels: "link", model: "ok", planner: "script", keep_days: 30 };
const id = (n: number) => String(n).repeat(32);
const fact = (value: string) => ({ value, source: "user", quote: value });
const from = (city: string) => ({ origin: fact(city), destination: fact("Goa") });
const noon = (ahead: number) => new Date(`${isoDay(ahead)}T12:00:00`).toISOString();
const row = (n: number, city: string, updated: string) => ({
  trip_id: id(n),
  trip: from(city),
  updated,
  said: `${city} to Goa please`,
});
const view = (n: number, city: string) => ({
  trip_id: id(n),
  trip: from(city),
  runs: [{ run_id: n, input: `${city} to Goa please`, events: [] }],
});
const json = (body: unknown, status = 200) => new Response(status === 204 ? null : JSON.stringify(body), { status });

/** The answer for each "METHOD /path". A call that is not here fails. */
function agent(answers: Record<string, () => Response>) {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const call = `${init?.method ?? "GET"} ${url}`;
      calls.push(call);
      const none = () => json({ bookings: [] });
      const answer = { "GET /healthz": () => json(HEALTH), "GET /v1/agent/bookings": none, ...answers }[call];
      return answer ? Promise.resolve(answer()) : Promise.reject(new Error(call));
    }),
  );
  return calls;
}
const profile = async () => {
  await userEvent.click(await screen.findByRole("link", { name: "Profile" }));

  return screen.findByRole("heading", { level: 2, name: "Profile" });
};

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  sessionStorage.clear();
  history.replaceState(null, "", "/");
});

it("lists all chats by day, page by page, and says who can see them", async () => {
  const last = noon(-40);
  const calls = agent({
    "GET /v1/agent/trips": () =>
      json({ trips: [row(1, "Delhi", noon(0)), row(2, "Pune", noon(-1)), row(3, "Kochi", last)], more: true }),
    [`GET /v1/agent/trips?before=${encodeURIComponent(last)}`]: () =>
      json({ trips: [row(4, "Agra", last)], more: false }),
  });
  render(<App />);
  expect(await profile()).toHaveFocus();
  expect(document.title).toBe("Profile: BookingDesk");
  expect(screen.getByText(/no login yet.*sees the same chats/i)).toBeVisible();
  expect(await screen.findByRole("list", { name: "Today" })).toHaveTextContent("Delhi to Goa please");
  expect(screen.getByRole("list", { name: "Yesterday" })).toHaveTextContent("Pune to Goa");
  await userEvent.click(screen.getByRole("button", { name: "Show more" }));
  expect(await screen.findByRole("button", { name: /^Agra to Goa/ })).toBeVisible();
  expect(screen.getAllByRole("list")).toHaveLength(3); // the same day is one list
  expect(screen.queryByRole("button", { name: "Show more" })).toBeNull();
  expect(calls.filter((c) => c.includes("before"))).toHaveLength(1);
});

it("opens a chat, and deletes one only after a yes", async () => {
  const calls = agent({
    "GET /v1/agent/trips": () => json({ trips: [row(1, "Delhi", noon(0)), row(2, "Pune", noon(0))], more: false }),
    [`GET /v1/agent/trips/${id(1)}`]: () => json(view(1, "Delhi")),
    [`DELETE /v1/agent/sessions/${id(2)}`]: () => json(null, 204),
  });
  vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
  render(<App />);
  await profile();
  const remove = await screen.findByRole("button", { name: "Delete Pune to Goa" });
  await userEvent.click(remove);
  expect(calls).not.toContain(`DELETE /v1/agent/sessions/${id(2)}`);
  await userEvent.click(remove);
  await waitFor(() => expect(screen.queryByText("Pune to Goa")).toBeNull());
  await userEvent.click(screen.getByRole("button", { name: /^Delhi to Goa/ }));
  expect(await screen.findByLabelText("Message")).toBeVisible();
  expect(within(screen.getByRole("list", { name: "Conversation" })).getByText("Delhi to Goa please")).toBeVisible();
  expect(location.hash).toBe("");
});

it("leaves the open chat when the history deletes it", async () => {
  sessionStorage.setItem("bookingdesk-trip", id(1));
  agent({
    "GET /v1/agent/trips": () => json({ trips: [row(1, "Delhi", noon(0))], more: false }),
    [`GET /v1/agent/trips/${id(1)}`]: () => json(view(1, "Delhi")),
    [`DELETE /v1/agent/sessions/${id(1)}`]: () => json(null, 204),
  });
  vi.spyOn(window, "confirm").mockReturnValue(true);
  render(<App />);
  expect(await screen.findByText("Delhi to Goa please")).toBeVisible();
  await profile();
  await userEvent.click(await screen.findByRole("button", { name: "Delete Delhi to Goa" }));
  expect(await screen.findByText(/^No chats yet/)).toBeVisible();
  expect(sessionStorage.length).toBe(0);
  await userEvent.click(screen.getByRole("link", { name: "Back" }));
  expect(await screen.findByRole("heading", { name: "Where to?" })).toBeVisible();
});

it("shows nothing of a search that still works in the chat of another trip", async () => {
  let out!: ReadableStreamDefaultController<Uint8Array>;
  const events = new ReadableStream<Uint8Array>({ start: (c) => void (out = c) });
  const send = (e: { type: string }) =>
    act(async () => out.enqueue(new TextEncoder().encode(`event: ${e.type}\n` + `data: ${JSON.stringify(e)}\n\n`)));
  agent({
    "POST /v1/agent/runs": () => new Response(events),
    "GET /v1/agent/trips": () => json({ trips: [row(2, "Pune", noon(0))], more: false }),
    [`GET /v1/agent/trips/${id(2)}`]: () => json(view(2, "Pune")),
  });
  render(<App />);
  await userEvent.type(await screen.findByLabelText("Message"), "Delhi to Goa{Enter}");
  await profile();
  await userEvent.click(await screen.findByRole("button", { name: /^Pune to Goa/ }));
  expect(await screen.findByText("Pune to Goa please")).toBeVisible();
  await send({ type: "trip", trip: from("Delhi"), trip_id: id(1), run_id: 1 } as never);
  await send({ type: "question", field: null, text: "Only for Delhi" } as never);
  await act(async () => out.close());
  expect(screen.queryByText("Only for Delhi")).toBeNull();
  expect(screen.getByRole("img")).toHaveAccessibleName("Map: Pune to Goa");
  expect(sessionStorage.getItem("bookingdesk-trip")).toBe(id(2));
  expect(screen.getByRole("button", { name: "New trip" })).toBeEnabled();
});

it("shows a new chat as soon as the agent has it, also when the list came first", async () => {
  let out!: ReadableStreamDefaultController<Uint8Array>;
  const events = new ReadableStream<Uint8Array>({ start: (c) => void (out = c) });
  let trips = [row(2, "Pune", noon(0))];
  agent({
    "POST /v1/agent/runs": () => new Response(events),
    "GET /v1/agent/trips": () => json({ trips, more: false }),
  });
  render(<App />);
  await userEvent.type(await screen.findByLabelText("Message"), "Delhi to Goa{Enter}");
  await profile();
  expect(await screen.findByRole("button", { name: /^Pune to Goa/ })).toBeVisible();
  expect(screen.queryByRole("button", { name: /^Delhi to Goa/ })).toBeNull();
  trips = [row(1, "Delhi", noon(0)), ...trips];
  const saved = { type: "trip", trip: from("Delhi"), trip_id: id(1), run_id: 1 };
  await act(async () => out.enqueue(new TextEncoder().encode(`event: trip\ndata: ${JSON.stringify(saved)}\n\n`)));
  expect(await screen.findByRole("button", { name: /^Delhi to Goa/ })).toBeVisible();
  await act(async () => out.close());
});

it("keeps the list and says so when a chat does not open or is not deleted", async () => {
  agent({ "GET /v1/agent/trips": () => json({ trips: [row(1, "Delhi", noon(0))], more: false }) });
  vi.spyOn(window, "confirm").mockReturnValue(true);
  render(<App />);
  await profile();
  await userEvent.click(await screen.findByRole("button", { name: /^Delhi to Goa/ }));
  expect(await screen.findByRole("alert")).toHaveTextContent("The chat did not open. Try again.");
  await userEvent.click(screen.getByRole("button", { name: "Delete Delhi to Goa" }));
  await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("The chat was not deleted. Try again."));
  expect(screen.getByRole("button", { name: /^Delhi to Goa/ })).toBeVisible();
});

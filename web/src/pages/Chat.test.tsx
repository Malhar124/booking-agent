import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AgentState } from "@/api/agent";
import Chat from "./Chat";

const SID = "a".repeat(32);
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

function sse(events: [string, unknown][]): Response {
  const text = events.map(([e, d]) => `event: ${e}\r\ndata: ${JSON.stringify(d)}\r\n\r\n`).join("");
  return new Response(text, { headers: { "Content-Type": "text/event-stream" } });
}
const json = (body: unknown) => new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json" } });
const reply = (text: string, state: Partial<AgentState>) => ({ type: "reply", text, state: { ...EMPTY, ...state } });

afterEach(() => vi.unstubAllGlobals());

describe("Chat", () => {
  it("shows each step, then books only after the user confirms", async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(
        sse([
          ["step", { type: "step", step: "route", domain: "restaurant", path: "local", latency_ms: 1650 }],
          [
            "step",
            { type: "step", step: "extract", values: { city: "San Jose" }, dropped: { date: "today" }, path: "cache" },
          ],
          ["step", { type: "step", step: "plan", by: "rules", error: "no_key", tool: "FindRestaurants" }],
          ["step", { type: "step", step: "tool", intent: "FindRestaurants", args: {}, found: 1 }],
          ["reply", { ...reply("I found these options.", SEARCHED), session_id: SID }],
        ]),
      )
      .mockResolvedValueOnce(json([reply("Please confirm.", { results: [OPTION], pending: PENDING })]))
      .mockResolvedValueOnce(
        json([
          reply("Booked. Your confirmation number is BD-ABC123.", {
            bookings: [{ ...PENDING, confirmation: "BD-ABC123" }],
          }),
        ]),
      );
    vi.stubGlobal("fetch", fetch);
    render(<Chat />);

    await userEvent.type(screen.getByLabelText("Message"), "Italian in San Jose");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("I found these options.")).toBeInTheDocument();
    const trace = screen.getByRole("region", { name: "Last turn" });
    expect(within(trace).getByText("LOCAL")).toBeInTheDocument();
    expect(within(trace).getByText(/Dropped, not in the message: date: today/)).toBeInTheDocument();
    expect(within(trace).getByText(/Rules \(Gemma: no_key\)/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Choose Il Forno" }));
    const card = await screen.findByRole("region", { name: "Confirm this booking" });
    expect(within(card).getByText("7 pm")).toBeInTheDocument();
    expect(JSON.parse(String((fetch.mock.calls[1] as [string, RequestInit])[1].body))).toEqual({ index: 0 });

    await userEvent.click(within(card).getByRole("button", { name: "Confirm booking" }));
    expect(await screen.findByText(/BD-ABC123\./)).toBeInTheDocument();
    const [url, init] = fetch.mock.calls[2] as [string, RequestInit];
    expect(url).toBe(`/v1/agent/sessions/${SID}/confirm`);
    expect(JSON.parse(String(init.body))).toEqual({ accept: true });
    expect(screen.queryByRole("region", { name: "Confirm this booking" })).not.toBeInTheDocument();
  });

  it("hides the options once the user has moved on from the search", async () => {
    const chosen = { ...SEARCHED, intents: { restaurant: "ReserveRestaurant" } };
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(sse([["reply", { ...reply("What time?", chosen), session_id: SID }]])),
    );
    render(<Chat />);
    await userEvent.type(screen.getByLabelText("Message"), "book Il Forno");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("What time?")).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Options" })).not.toBeInTheDocument();
  });

  it("explains a failed turn", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(sse([["error", { code: "agent_error", message: "The agent failed on this message." }]])),
    );
    render(<Chat />);
    await userEvent.type(screen.getByLabelText("Message"), "hi");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The agent failed on this message.");
    await userEvent.type(screen.getByLabelText("Message"), "again");
    expect(screen.getByRole("button", { name: "Send" })).toBeEnabled(); // not stuck in a busy state
  });
});

import { act, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import App from "./App";

const HEALTH = { status: "ok", flights: "link", hotels: "link", model: "ok", planner: "script", keep_days: 7 };
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

/** The agent with this health. null: it does not answer. */
function agent(health: object | null) {
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      if (!health) return Promise.reject(new Error("down"));
      if (url === "/healthz") return Promise.resolve(json({ ...HEALTH, ...health }));
      if (url === "/v1/agent/trips") return Promise.resolve(json({ trips: [] }));
      if (url === "/v1/agent/bookings") return Promise.resolve(json({ bookings: [] }));
      return Promise.resolve(json({ detail: { code: "no_login", message: "log in" } }, 401));
    }),
  );
}
const go = (hash: string) =>
  act(() => {
    location.hash = hash;
    dispatchEvent(new HashChangeEvent("hashchange"));
  });

afterEach(() => {
  vi.unstubAllGlobals();
  history.replaceState(null, "", "/");
});

it.each([
  ["the first screen", { login: "off" }, "Where to?"],
  ["the login page", { login: "email" }, "Log in"],
])("has the three pages on %s, and a way back", async (_, health, first) => {
  agent(health);
  render(<App />);
  await screen.findByRole("heading", { name: first });
  const links = within(await screen.findByRole("navigation", { name: "About BookingDesk" })).getAllByRole("link");
  expect(links.map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
    ["Help", "#help"],
    ["Privacy", "#privacy"],
    ["Terms", "#terms"],
  ]);
  go("#privacy");
  const title = screen.getByRole("heading", { level: 2, name: "Privacy" });
  expect(title).toHaveFocus(); // a screen reader starts at the new page
  expect(document.title).toBe("Privacy: BookingDesk");
  expect(screen.getByRole("link", { name: "Back" })).toHaveAttribute("href", "#");
  go("");
  expect(screen.getByRole("heading", { name: first })).toBeVisible();
  expect(document.title).toBe("BookingDesk");
});

it.each([
  ["sqlite", /A restart of the public server deletes them sooner\./, /Supabase/],
  ["postgres", /The database with your trips is from Supabase, also in Mumbai\./, /deletes them sooner/],
])("says where the trips are, with %s", async (database, said, not) => {
  agent({ database });
  history.replaceState(null, "", "/#privacy");
  render(<App />);
  expect(await screen.findByText(said)).toBeVisible();
  expect(screen.queryByText(not)).toBeNull();
});

it("opens a page with no answer from the agent, and promises no number of days", async () => {
  agent(null);
  history.replaceState(null, "", "/#privacy");
  render(<App />);
  expect(screen.getByRole("heading", { name: "Privacy" })).toBeVisible();
  expect(await screen.findByText(/for a limited number of days after the last message/)).toBeVisible();
});

it("says how long a trip stays, and who can see it", async () => {
  agent({ login: "off" });
  history.replaceState(null, "", "/#privacy");
  const { unmount } = render(<App />);
  expect(await screen.findByText(/for up to 7 days after the last message/)).toBeVisible();
  expect(screen.getByText(/can see the same trips/)).toBeVisible();
  expect(screen.queryByText(/cookie keeps you logged in/)).toBeNull();
  unmount();
  agent({ login: "email" });
  render(<App />);
  expect(await screen.findByText(/cookie keeps you logged in/)).toBeVisible();
  expect(screen.queryByText(/can see the same trips/)).toBeNull();
});

it("names the contact address, or says that there is none", async () => {
  agent({ contact: "help@example.com" });
  history.replaceState(null, "", "/#help");
  const { unmount } = render(<App />);
  expect(await screen.findByRole("link", { name: "help@example.com" })).toHaveAttribute(
    "href",
    "mailto:help@example.com",
  );
  unmount();
  agent({ contact: "" });
  render(<App />);
  expect(await screen.findByText(/no contact address yet/)).toBeVisible();
});

it("shows no pages with the agent of before: they describe the new one", async () => {
  agent({ planner: "classic" });
  history.replaceState(null, "", "/#privacy");
  render(<App />);
  expect(await screen.findByRole("heading", { name: "Where to?" })).toBeVisible();
  expect(screen.queryByRole("navigation", { name: "About BookingDesk" })).toBeNull();
});

it("says why it keeps the data, what Google's part is for, and what a person can do", async () => {
  agent({ login: "google", login_url: "/v1/agent/login/google", database: "postgres" });
  history.replaceState(null, "", "/#privacy");
  render(<App />);
  expect(
    await screen.findByText(/^To plan your trip, to help you with a flight that you booked, to show your chats again/),
  ).toBeVisible();
  expect(screen.getByText(/uses them only to log you in and to keep your chats apart/)).toBeVisible();
  expect(screen.getByText(/“Delete account” takes back your agreement/)).toBeVisible();
  expect(screen.getByText(/Vercel sees your network address/)).toBeVisible();
});

it("says who can use it", async () => {
  agent({ login: "google", login_url: "/v1/agent/login/google" });
  history.replaceState(null, "", "/#terms");
  render(<App />);
  expect(await screen.findByText(/You must be 18 or older/)).toBeVisible();
});

it("says who runs it, what it does not pay for, and which law applies", async () => {
  agent({});
  history.replaceState(null, "", "/#terms");
  render(<App />);
  expect(await screen.findByRole("heading", { name: "Who runs it" })).toBeVisible();
  expect(screen.getByText(/One person in India runs BookingDesk, for free\./)).toHaveTextContent(
    /does not pay for a loss that comes from it\. The law of India applies\.$/,
  );
  expect(screen.queryByText("Not decided yet")).toBeNull();
});

it("marks the legal pages as a draft", async () => {
  agent({});
  history.replaceState(null, "", "/#terms");
  render(<App />);
  expect(await screen.findByText(/^This is a draft/)).toBeVisible();
});

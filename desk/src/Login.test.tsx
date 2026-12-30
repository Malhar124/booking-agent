import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "./App";

const HEALTH = { status: "ok", flights: "link", hotels: "link", model: "ok" };
const TID = "b".repeat(32);
const KEY = "k".repeat(43);
const ANN = { email: "ann@example.com" };
const fact = (value: string) => ({ value, source: "user", quote: value });
const TRIP = {
  origin: fact("Delhi"),
  destination: fact("Goa"),
  date_from: fact("2027-01-14"),
  date_to: fact("2027-01-14"),
};
const json = (body: unknown, status = 200) => new Response(status === 204 ? null : JSON.stringify(body), { status });
const refuse = (status: number, code: string, message: string) => json({ detail: { code, message } }, status);
const OUT = () => refuse(401, "no_login", "You are logged out. Reload the page to log in.");

/** The answer for each "METHOD /path". A call that is not here fails. */
function agent(answers: Record<string, () => Response>) {
  const calls: [string, unknown][] = [];
  const all: Record<string, () => Response> = {
    "GET /healthz": () => json({ ...HEALTH, planner: "script", login: "email", keep_days: 7 }),
    "GET /v1/agent/bookings": () => json({ bookings: [] }),
    ...answers,
  };
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const call = `${init?.method ?? "GET"} ${url}`;
      calls.push([call, init?.body ? JSON.parse(String(init.body)) : undefined]);
      const answer = all[call];
      return answer ? Promise.resolve(answer()) : Promise.reject(new Error(call));
    }),
  );
  return calls;
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  sessionStorage.clear();
  history.replaceState(null, "", "/");
});

describe("login", () => {
  it.each([
    ["email", {}],
    ["google", { login_url: "/v1/agent/login/google" }],
  ])("says what BookingDesk is before it asks for an account (%s)", async (login, more) => {
    agent({
      "GET /healthz": () => json({ ...HEALTH, planner: "script", login, keep_days: 7, ...more }),
      "GET /v1/agent/me": OUT,
    });
    render(<App />);
    await screen.findByRole("heading", { name: "Log in" });
    expect(screen.getByText(/^BookingDesk compares flights and hotels in India/)).toBeVisible();
    const agree = screen.getByText(/When you log in, you agree to Privacy and Terms\.$/);
    const key = screen.getByText(/^(Send me a link|Continue with Google)$/);
    expect(agree.compareDocumentPosition(key)).toBe(Node.DOCUMENT_POSITION_FOLLOWING); // read before the press
  });

  it("sends a link, and says a refused address in words", async () => {
    let answer = refuse(422, "invalid_request", "pattern");
    const calls = agent({ "GET /v1/agent/me": OUT, "POST /v1/agent/login": () => answer });
    render(<App />);
    await userEvent.type(await screen.findByLabelText("Email"), "ann");
    await userEvent.click(screen.getByRole("button", { name: "Send me a link" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This is not an email address. Check it.");
    answer = json(null, 204);
    await userEvent.type(screen.getByLabelText("Email"), "@example.com{Enter}");
    expect(await screen.findByText(/^Open the link for ann@example.com/)).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(calls.at(-1)).toEqual(["POST /v1/agent/login", { email: "ann@example.com" }]);
  });

  it("uses a link only after a press, and takes the key out of the address", async () => {
    history.replaceState(null, "", `/#login=${KEY}`);
    const calls = agent({
      "GET /v1/agent/me": OUT,
      "POST /v1/agent/login/confirm": () => json(ANN),
      "GET /v1/agent/trips": () => json({ trips: [] }),
    });
    render(<App />);
    const press = await screen.findByRole("button", { name: "Log in to BookingDesk" });
    expect(location.hash).toBe("");
    expect(calls.map(([call]) => call)).not.toContain("POST /v1/agent/login/confirm");
    await userEvent.click(press);
    await userEvent.click(await screen.findByRole("link", { name: "Profile" }));
    expect(await screen.findByText("Logged in as ann@example.com")).toBeVisible();
    expect(calls).toContainEqual(["POST /v1/agent/login/confirm", { token: KEY }]);
  });

  it("asks for a new link when this one is old", async () => {
    history.replaceState(null, "", `/#login=${KEY}`);
    const old = "This link is old or was used. Ask for a new one.";
    agent({ "GET /v1/agent/me": OUT, "POST /v1/agent/login/confirm": () => refuse(401, "old_link", old) });
    render(<App />);
    await userEvent.click(await screen.findByRole("button", { name: "Log in to BookingDesk" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(old);
    expect(screen.getByLabelText("Email")).toBeVisible();
  });

  it("sends the browser to Google, and says when that did not work", async () => {
    const at = "https://desk.example.com/v1/agent/login/google";
    const google = () => json({ ...HEALTH, planner: "script", login: "google", login_url: at });
    history.replaceState(null, "", "/#login-failed");
    agent({ "GET /healthz": google, "GET /v1/agent/me": OUT });
    const { unmount } = render(<App />);
    const key = await screen.findByRole("link", { name: "Continue with Google" }); // no word for the logo
    expect(key).toHaveAttribute("href", at);
    expect(key.querySelector("img")).toHaveAttribute("src", expect.stringContaining("google"));
    expect(screen.queryByLabelText("Email")).toBeNull();
    expect(screen.getByRole("alert")).toHaveTextContent("You are not logged in. Try again.");
    await waitFor(() => expect(location.hash).toBe("")); // React does this after it draws the page
    unmount();
    render(<App />); // a reload does not say it again
    await screen.findByRole("link", { name: "Continue with Google" });
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("says in the privacy text what comes from Google", async () => {
    history.replaceState(null, "", "/#privacy");
    agent({ "GET /healthz": () => json({ ...HEALTH, planner: "script", login: "google" }), "GET /v1/agent/me": OUT });
    render(<App />);
    expect(await screen.findByText(/^Google gives BookingDesk your email address/)).toBeVisible();
    expect(screen.getByText(/^Only you, when you are logged in/)).toBeVisible();
  });

  it("opens a trip of the account, and a log out leaves no trip in this browser", async () => {
    agent({
      "GET /v1/agent/me": () => json(ANN),
      "GET /v1/agent/trips": () => json({ trips: [{ trip_id: TID, trip: TRIP, updated: "2026-12-26" }] }),
      [`GET /v1/agent/trips/${TID}`]: () =>
        json({ trip_id: TID, trip: TRIP, runs: [{ run_id: 1, input: "Delhi to Goa please", events: [] }] }),
      "POST /v1/agent/logout": () => json(null, 204),
    });
    render(<App />);
    await userEvent.click(await screen.findByRole("button", { name: /^Delhi to Goa\s*January 14th/ }));
    expect(await screen.findByText("Delhi to Goa please")).toBeVisible();
    expect(sessionStorage.length).toBe(1);
    await userEvent.click(screen.getByRole("button", { name: "New trip" }));
    await screen.findByRole("list", { name: "Your trips" });
    await userEvent.click(screen.getByRole("link", { name: "Profile" }));
    expect(await screen.findByText("A chat stays for up to 7 days after its last message.")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Log out" }));
    expect(await screen.findByLabelText("Email")).toBeVisible();
    expect(sessionStorage.length).toBe(0);
  });

  it("logs out in all browsers, and has a file with all data", async () => {
    const calls = agent({
      "GET /v1/agent/me": () => json(ANN),
      "GET /v1/agent/trips": () => json({ trips: [] }),
      "POST /v1/agent/logout?everywhere=true": () => json(null, 204),
    });
    render(<App />);
    await userEvent.click(await screen.findByRole("link", { name: "Profile" }));
    const file = await screen.findByRole("link", { name: "Download my data" });
    expect(file).toHaveAttribute("href", "/v1/agent/me/data");
    expect(file).toHaveAttribute("download");
    await userEvent.click(screen.getByRole("button", { name: "Log out everywhere" }));
    expect(await screen.findByLabelText("Email")).toBeVisible();
    expect(calls.map(([call]) => call)).toContain("POST /v1/agent/logout?everywhere=true");
  });

  it("deletes the account only after a yes", async () => {
    const calls = agent({
      "GET /v1/agent/me": () => json(ANN),
      "GET /v1/agent/trips": () => json({ trips: [] }),
      "DELETE /v1/agent/me": () => json(null, 204),
    });
    const sure = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    render(<App />);
    await userEvent.click(await screen.findByRole("link", { name: "Profile" }));
    const key = await screen.findByRole("button", { name: "Delete account" });
    await userEvent.click(key);
    expect(calls.map(([call]) => call)).not.toContain("DELETE /v1/agent/me");
    await userEvent.click(key);
    expect(await screen.findByLabelText("Email")).toBeVisible();
    expect(sure).toHaveBeenCalledTimes(2);
  });

  it("says how to go on when the login ended during the work", async () => {
    agent({
      "GET /v1/agent/me": () => json(ANN),
      "GET /v1/agent/trips": () => json({ trips: [] }),
      "POST /v1/agent/runs": OUT,
    });
    render(<App />);
    await userEvent.type(await screen.findByLabelText("Message"), "Delhi to Goa{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("You are logged out. Reload the page to log in.");
    expect(screen.getByRole("alert")).not.toHaveTextContent("Try again");
    expect(screen.getByLabelText("Message")).toHaveValue("Delhi to Goa");
  });
});

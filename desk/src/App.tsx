import { type FormEvent, useEffect, useRef, useState } from "react";
import {
  type AgentEvent,
  type AgentState,
  ApiError,
  type Health,
  type Link,
  type StepEvent,
  agentApi,
  streamChat,
} from "./api";
import { Details, OpenLink, Ticket, nameOf } from "./Ticket";
import { Trace, fields } from "./Trace";

interface Line {
  role: "user" | "agent";
  text: string;
  link?: Link;
}

const EXAMPLES = [
  "Flights from New York to Chicago on March 5th",
  "A hotel in San Diego from March 10th for 3 nights",
  "Italian food in San Jose",
];
const FLIGHT_PRICES = "Prices that Aviasales users found in the last 48 hours. The site shows the price now.";
const SOURCES: Record<string, string> = {
  SearchOnewayFlight: FLIGHT_PRICES,
  SearchRoundtripFlights: FLIGHT_PRICES,
  SearchHotel: "Prices from Google Hotels. The site shows the price now.",
  FindRestaurants: "Sample restaurants from the SGD dataset. A booking here is a demo: nothing real is booked.",
};
const BUTTON =
  "inline-flex min-h-11 items-center justify-center rounded-sm px-4 py-2 font-bold disabled:cursor-not-allowed disabled:opacity-50";
const PRIMARY = `${BUTTON} bg-ink text-white hover:bg-ink/85`;
const SECONDARY = `${BUTTON} border-2 border-ink bg-ticket hover:bg-concrete`;

function Status({ health }: { health: Health | null | undefined }) {
  return (
    <section aria-labelledby="status-heading" className="space-y-2">
      <h2 id="status-heading" className="text-lg font-extrabold">
        Live prices
      </h2>
      {health === undefined && <p className="text-sm text-muted">Asking the agent</p>}
      {health === null && <p className="text-sm">The agent is not reachable. Start it with make dev.</p>}
      {health && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
          <dt className="text-muted">Flights</dt>
          <dd>
            {health.flights === "travelpayouts" ? "On, from Travelpayouts" : "Off: you get a search on Aviasales"}
          </dd>
          <dt className="text-muted">Hotels</dt>
          <dd>{health.hotels === "hasdata" ? "On, from HasData" : "Off: you get a search on Booking.com"}</dd>
          <dt className="text-muted">Planner</dt>
          <dd>{health.planner === "gemma" ? "Gemma" : "Rules (no Gemini key)"}</dd>
        </dl>
      )}
    </section>
  );
}

export default function App() {
  const [lines, setLines] = useState<Line[]>([]);
  const [state, setState] = useState<AgentState | null>(null);
  const [steps, setSteps] = useState<StepEvent[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [health, setHealth] = useState<Health | null | undefined>(undefined); // undefined: asking
  const sid = useRef<string | null>(null);

  useEffect(() => {
    agentApi.health().then(setHealth, () => setHealth(null));
  }, []);

  function apply(e: AgentEvent) {
    if (e.type === "step") return setSteps((s) => [...s, e]);
    if (e.session_id) sid.current = e.session_id;
    setState(e.state);
    setLines((l) => [...l, { role: "agent", text: e.text, link: e.link }]);
  }

  async function run(said: string, work: () => Promise<void>) {
    setLines((l) => [...l, { role: "user", text: said }]);
    setSteps([]);
    setError(null);
    setBusy(true);
    try {
      await work();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "The agent is not reachable. Start it with make dev.");
    } finally {
      setBusy(false);
    }
  }

  function send(ev: FormEvent) {
    ev.preventDefault();
    const text = draft.trim();
    if (!text || busy) return;
    setDraft("");
    void run(text, async () => {
      for await (const e of streamChat(text, sid.current)) apply(e);
    });
  }

  const act = (said: string, call: (id: string) => Promise<AgentEvent[]>) =>
    sid.current && void run(said, async () => (await call(sid.current!)).forEach(apply));
  // Options belong to the search that found them: hide them once the user has moved on.
  const searching = state?.domain && !state.pending && state.intents[state.domain] === state.searched;
  const options = searching ? state.results : [];

  return (
    <>
      <header className="bg-sign">
        <div className="mx-auto max-w-6xl px-4 pt-[max(1.25rem,env(safe-area-inset-top))] pb-5 sm:px-6">
          <h1 className="text-4xl font-extrabold tracking-tight">BookingDesk</h1>
          <p className="mt-1 max-w-prose font-semibold">
            Ask for a flight or a hotel in your own words. You book it on the site that sells it.
          </p>
        </div>
      </header>

      <div className="mx-auto grid max-w-6xl grid-cols-1 gap-x-10 gap-y-10 px-4 py-6 sm:px-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <main className="min-w-0 space-y-5">
          {lines.length === 0 && (
            <section aria-labelledby="try-heading" className="space-y-2">
              <h2 id="try-heading" className="font-extrabold">
                Try one
              </h2>
              <ul className="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
                {EXAMPLES.map((x) => (
                  <li key={x}>
                    <button
                      type="button"
                      className={`${SECONDARY} w-full text-left sm:w-auto`}
                      onClick={() => setDraft(x)}
                    >
                      {x}
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}

          <ol className="space-y-3" aria-live="polite" aria-label="Conversation">
            {lines.map((l, i) => (
              <li
                key={i}
                className={
                  l.role === "user"
                    ? "ml-auto w-fit max-w-[85%] rounded-md bg-ink px-3 py-2 text-white"
                    : "max-w-[85%] space-y-3 rounded-md border border-rule bg-ticket px-3 py-2"
                }
              >
                <p className="whitespace-pre-line">
                  <span className="sr-only">{l.role === "user" ? "You: " : "BookingDesk: "}</span>
                  {l.text}
                </p>
                {l.link && <OpenLink link={l.link} />}
              </li>
            ))}
            {busy && <li className="text-muted">BookingDesk is working on it</li>}
          </ol>

          {options.length > 0 && (
            <div className="space-y-3">
              <ul className="space-y-3" aria-label="Options">
                {options.map((o, i) => (
                  <li key={i}>
                    <Ticket option={o}>
                      {o.link && o.site ? (
                        <OpenLink link={{ site: o.site, url: o.link }} name={nameOf(o)} />
                      ) : (
                        <button
                          type="button"
                          className={`${SECONDARY} w-full`}
                          disabled={busy}
                          aria-label={`Choose ${nameOf(o)}`}
                          onClick={() => act(`Choose ${nameOf(o)}`, (id) => agentApi.select(id, i))}
                        >
                          Choose
                        </button>
                      )}
                    </Ticket>
                  </li>
                ))}
              </ul>
              {state?.searched && <p className="text-sm text-muted">{SOURCES[state.searched]}</p>}
            </div>
          )}

          {state?.pending && (
            <section
              aria-label="Confirm this booking"
              className="space-y-3 rounded-md border-2 border-ink bg-ticket p-4"
            >
              <h2 className="text-lg font-extrabold">Confirm this booking</h2>
              <Details values={state.pending.args} />
              <p className="text-sm text-muted">Sample data: nothing real is booked.</p>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  className={PRIMARY}
                  disabled={busy}
                  onClick={() => act("Confirm booking", (id) => agentApi.confirm(id, true))}
                >
                  Confirm booking
                </button>
                <button
                  type="button"
                  className={SECONDARY}
                  disabled={busy}
                  onClick={() => act("Cancel", (id) => agentApi.confirm(id, false))}
                >
                  Cancel
                </button>
              </div>
            </section>
          )}

          {error && (
            <div role="alert" className="rounded-md border-l-4 border-alert bg-ticket px-3 py-2">
              <p className="font-bold text-alert">No answer</p>
              <p>{error}</p>
            </div>
          )}

          <form onSubmit={send} className="flex items-end gap-2">
            <div className="grow space-y-1">
              <label htmlFor="message" className="block text-sm font-bold">
                Message
              </label>
              <input
                id="message"
                value={draft}
                maxLength={2000}
                onChange={(e) => setDraft(e.target.value)}
                autoComplete="off"
                enterKeyHint="send"
                className="min-h-11 w-full rounded-sm border-2 border-ink bg-ticket px-3 text-base"
              />
            </div>
            <button type="submit" className={PRIMARY} disabled={busy || !draft.trim()}>
              Send
            </button>
          </form>
        </main>

        <aside className="space-y-10">
          <Trace steps={steps} busy={busy} />
          <Status health={health} />
          {state && state.bookings.length > 0 && (
            <section aria-labelledby="bookings-heading" className="space-y-2">
              <h2 id="bookings-heading" className="text-lg font-extrabold">
                Sample bookings
              </h2>
              <ul className="space-y-2 text-sm">
                {state.bookings.map((b) => (
                  <li key={b.confirmation} className="rounded-md border border-rule bg-ticket p-3">
                    <p className="font-bold">{b.confirmation}</p>
                    <p className="text-muted">{fields(b.args)}</p>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </aside>
      </div>
    </>
  );
}

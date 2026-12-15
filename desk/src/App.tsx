import { type FormEvent, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import {
  type AgentEvent,
  type AgentState,
  ApiError,
  type Domain,
  type Fields,
  type Health,
  type Link,
  type StepEvent,
  agentApi,
  streamChat,
} from "./api";
import { Details, OpenLink, Ticket, cheapest } from "./Ticket";
import { Trace, doing } from "./Trace";
import { QuickAnswers, Trip, ask, gaps } from "./Trip";
import { Icon, PRIMARY, SECONDARY, Window, nameOf } from "./ui";

interface Line {
  role: "user" | "agent";
  text: string;
  link?: Link;
  steps?: StepEvent[];
  options?: Fields[]; // what this answer found
}

const EXAMPLES: [Domain, string][] = [
  ["flight", "Flights from New York to Chicago on March 5th"],
  ["hotel", "A hotel in San Diego from March 10th for 3 nights"],
  ["restaurant", "Italian food in San Jose"],
];
const OFFLINE = "The agent is not reachable. Start it with make dev.";
const FLIGHT_PRICES = "Prices that Aviasales users found in the last 48 hours. The site shows the price now.";
const SOURCES: Record<string, string> = {
  SearchOnewayFlight: FLIGHT_PRICES,
  SearchRoundtripFlights: FLIGHT_PRICES,
  SearchHotel: "Prices from Google Hotels. The site shows the price now.",
  FindRestaurants: "Sample restaurants from the SGD dataset. A booking here is a demo: nothing real is booked.",
};
const DOMAINS: unknown[] = ["flight", "hotel", "restaurant"] satisfies Domain[];

function Status({ health }: { health: Health | null | undefined }) {
  if (!health) return <p className="text-sm">{health === null ? OFFLINE : "Connecting to the agent"}</p>;
  return (
    <section aria-label="Live prices">
      <dl className="flex flex-wrap gap-x-6 gap-y-1 text-sm">
        {[
          ["Flights", health.flights === "travelpayouts" ? "recent prices" : "a search on Aviasales"],
          ["Hotels", health.hotels === "hasdata" ? "live prices" : "a search on Booking.com"],
          ["Restaurants", "sample data"],
        ].map(([name, what]) => (
          <div key={name} className="flex gap-1.5">
            <dt className="font-semibold">{name}</dt>
            <dd className="text-muted">{what}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

/** The listing that the agent writes out repeats the tickets: keep how many, and what to do while they are open. */
function found(options: Fields[], text: string, open: boolean): string {
  const what = options[0]?.restaurant_name ? "restaurant" : options[0]?.hotel_name ? "hotel" : "flight";
  return `I found ${options.length} ${what}${options.length === 1 ? "" : "s"}. ${open ? text.split("\n").at(-1) : ""}`;
}

const summary = (b: Fields) =>
  [b.restaurant_name, b.city, b.date, b.time, b.party_size && `${b.party_size} guests`].filter(Boolean).join(", ");

/** The text of an answer: a question for a missing detail is asked in plain words. */
function wording(l: Line, open: boolean): string {
  if (l.options) return found(l.options, l.text, open);
  const missing = l.steps?.findLast((s) => s.step === "tool")?.missing;
  return Array.isArray(missing) ? ask(String(missing[0]), l.text) : l.text;
}

export default function App() {
  const [lines, setLines] = useState<Line[]>([]);
  const [state, setState] = useState<AgentState | null>(null);
  const [steps, setSteps] = useState<StepEvent[]>([]); // of the turn that runs now
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [health, setHealth] = useState<Health | null | undefined>(undefined); // undefined: asking
  const sid = useRef<string | null>(null);
  const turn = useRef<HTMLLIElement>(null); // the user's last message

  useEffect(() => {
    agentApi.health().then(setHealth, () => setHealth(null));
  }, []);
  // Each turn starts at the top of the screen, so a long answer is read from its start.
  useEffect(() => {
    turn.current?.scrollIntoView?.({ block: "start" }); // jsdom has none
  }, [lines]);

  async function run(said: string, work: (apply: (e: AgentEvent) => void) => Promise<void>) {
    const done: StepEvent[] = [];
    const apply = (e: AgentEvent) => {
      if (e.type === "step") {
        done.push(e);
        return setSteps([...done]);
      }
      if (e.session_id) sid.current = e.session_id;
      const listed = done.some((s) => typeof s.found === "number" && s.found > 0);
      setState(e.state);
      const text = e.state.pending ? "Check the details, then confirm the booking." : e.text; // the card has them
      setLines((l) => [
        ...l,
        { role: "agent", text, link: e.link, steps: done, options: listed ? e.state.results : undefined },
      ]);
    };
    const begin = () => {
      setLines((l) => [...l, { role: "user", text: said }]);
      setSteps([]);
      setError(null);
      setBusy(true);
    };
    const still = !document.startViewTransition || matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (lines.length > 0 || still) begin();
    else await document.startViewTransition(() => flushSync(begin)).updateCallbackDone; // else a fast error comes first
    try {
      await work(apply);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : OFFLINE);
      return false;
    } finally {
      setBusy(false);
    }
    return true;
  }

  /** `sent` is what the agent reads, when a button says it differently. */
  async function say(said: string, sent = said) {
    if (busy) return;
    const ok = await run(said, async (apply) => {
      for await (const e of streamChat(sent, sid.current)) apply(e);
    });
    if (!ok) setDraft((d) => d || said); // the agent kept nothing of a failed turn: send it again
  }

  function send(ev: FormEvent) {
    ev.preventDefault();
    const text = draft.trim();
    if (!text || busy) return;
    setDraft("");
    void say(text);
  }

  const act = (said: string, call: (id: string) => Promise<AgentEvent[]>) =>
    sid.current && void run(said, async (apply) => (await call(sid.current!)).forEach(apply));
  const choose = (o: Fields, i: number) => act(`Choose ${nameOf(o)}`, (id) => agentApi.select(id, i));

  function startOver() {
    sid.current = null;
    setLines([]);
    setState(null);
    setSteps([]);
    setError(null);
    setDraft("");
  }

  const started = lines.length > 0;
  // The details show as soon as they are read: the reply can take many seconds more.
  const routed = busy ? steps.find((s) => s.step === "route")?.domain : undefined;
  const domain = DOMAINS.includes(routed) ? (routed as Domain) : (state?.domain ?? null);
  const read = busy ? (steps.find((s) => s.step === "extract")?.values as Fields | undefined) : undefined;
  const known: Fields = { ...(domain && state?.slots[domain]), ...read };
  const intent = domain ? state?.intents[domain] : undefined;
  // Options belong to the search that found them: hide them once the user has moved on.
  const searching = state?.domain && !state.pending && state.intents[state.domain] === state.searched;
  const listing = state?.results.length ? lines.findLastIndex((l) => l.options) : -1;
  const answered = started && !busy && !error && !state?.pending && lines.at(-1)?.role === "agent";
  const asked = answered ? gaps(intent, known)[0] : undefined;
  const lastUser = lines.findLastIndex((l) => l.role === "user");

  return (
    <div className={`relative flex min-h-dvh flex-col ${started ? "" : "isolate"}`}>
      {!started && (
        <div className="sky absolute inset-0 -z-10 bg-[position:70%_100%] [view-transition-name:sky] before:absolute before:inset-0 before:bg-linear-to-b before:from-[#12357f]/70 before:via-[#12357f]/45 before:to-transparent before:to-70%" />
      )}

      <header
        className={`mx-auto flex w-full max-w-6xl items-center justify-between px-4 pt-[max(1rem,env(safe-area-inset-top))] pb-3 sm:px-6 ${started ? "" : "text-white"}`}
      >
        <h1 className="flex min-h-11 items-center gap-2.5 text-xl font-bold tracking-tight">
          <Window className={started ? "ring-ink!" : ""} />
          BookingDesk
        </h1>
        {started && (
          <button type="button" className={SECONDARY} disabled={busy} onClick={startOver}>
            New request
          </button>
        )}
      </header>

      <div
        className={`mx-auto flex w-full max-w-6xl grow flex-col ${started ? "lg:grid lg:grid-cols-[minmax(0,1fr)_21rem] lg:gap-x-12 lg:px-6" : "justify-center px-4 pb-10 sm:px-6"}`}
      >
        <main className={`flex min-w-0 flex-col ${started ? "grow px-4 sm:px-6 lg:px-0" : "gap-8"}`}>
          {started ? (
            <div className="grow py-5">
              <ol className="space-y-6" aria-live="polite" aria-label="Conversation">
                {lines.map((l, i) => {
                  if (l.role === "user")
                    return (
                      <li
                        key={i}
                        ref={i === lastUser ? turn : undefined}
                        className="ml-auto w-fit max-w-[85%] scroll-mt-36 rounded-sheet rounded-br-sm bg-mist px-4 py-2.5 lg:scroll-mt-6"
                      >
                        <span className="sr-only">You: </span>
                        {l.text}
                      </li>
                    );
                  const open = i === listing && searching;
                  return (
                    <li key={i} className="space-y-4">
                      <p className="max-w-prose text-lg leading-relaxed whitespace-pre-line">
                        <span className="sr-only">BookingDesk: </span>
                        {wording(l, Boolean(open))}
                      </p>
                      {open && (
                        <ul className="space-y-4" aria-label="Options">
                          {l.options!.map((o, n) => (
                            <li key={n}>
                              <Ticket option={o} trip={known} lowest={n === cheapest(l.options!)}>
                                {o.link && o.site ? (
                                  <OpenLink link={{ site: o.site, url: o.link }} name={nameOf(o)} />
                                ) : (
                                  <button
                                    type="button"
                                    className={PRIMARY}
                                    disabled={busy}
                                    aria-label={`Choose ${nameOf(o)}`}
                                    onClick={() => choose(o, n)}
                                  >
                                    Choose
                                  </button>
                                )}
                              </Ticket>
                            </li>
                          ))}
                        </ul>
                      )}
                      {open && <p className="max-w-prose text-sm text-muted">{SOURCES[state.searched!]}</p>}
                      {l.options && !open && (
                        <ul className="flex flex-wrap gap-2" aria-label="Earlier options">
                          {l.options.map((o, n) => (
                            <li key={n}>
                              {/* Only the last search can still be chosen from: the agent keeps no older one. */}
                              {i === listing && !o.link ? (
                                <button
                                  type="button"
                                  className={SECONDARY}
                                  disabled={busy}
                                  aria-label={`Choose ${nameOf(o)}`}
                                  onClick={() => choose(o, n)}
                                >
                                  {nameOf(o)}
                                </button>
                              ) : (
                                <span className="inline-block py-1 pr-3 text-muted">{nameOf(o)}</span>
                              )}
                            </li>
                          ))}
                        </ul>
                      )}
                      {l.link && <OpenLink link={l.link} quiet={Boolean(l.options)} />}
                      {i === lines.length - 1 && asked && (
                        <QuickAnswers key={asked} slot={asked} onSay={(text, sent) => void say(text, sent)} />
                      )}
                      {i === lines.length - 1 && <Trace steps={l.steps ?? []} />}
                    </li>
                  );
                })}
                {busy && (
                  <li className="flex items-center gap-3 text-lg text-muted">
                    <Window moving />
                    {doing(steps)}
                  </li>
                )}
              </ol>

              {state?.pending && (
                <section
                  aria-labelledby="confirm-heading"
                  className="mt-6 space-y-5 rounded-sheet bg-white p-5 shadow-sheet"
                >
                  <div>
                    <h2 id="confirm-heading" className="text-xl font-bold tracking-tight">
                      Confirm this booking
                    </h2>
                    <p className="text-muted">Sample data: nothing real is booked.</p>
                  </div>
                  <Details values={state.pending.args} />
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
                <div role="alert" className="mt-6 rounded-sheet bg-white p-5 shadow-sheet">
                  <p className="font-bold text-alert">No answer</p>
                  <p>{error}</p>
                </div>
              )}
            </div>
          ) : (
            <div className="text-white">
              <p className="text-[clamp(3.5rem,15vw,10rem)] leading-[0.95] font-bold tracking-[-0.045em] [font-stretch:112%]">
                Where to?
              </p>
              <p className="mt-4 max-w-[34rem] text-lg leading-snug font-medium text-pretty sm:text-xl">
                Ask for a flight, a hotel or a table in your own words. You book flights and hotels on the site that
                sells them.
              </p>
            </div>
          )}

          <div
            className={
              started
                ? "sticky bottom-0 z-10 -mx-4 bg-ground px-4 pt-1 sm:-mx-6 sm:px-6 pb-[max(1rem,env(safe-area-inset-bottom))]"
                : "max-w-3xl rounded-sheet bg-white p-2 shadow-[0_24px_60px_-20px_rgb(14_29_69/0.55)]"
            }
          >
            <form
              onSubmit={send}
              className={`flex items-center gap-2 bg-white [view-transition-name:composer] focus-within:ring-2 focus-within:ring-sky ${started ? "rounded-sheet p-2 shadow-sheet" : "rounded-control"}`}
            >
              <input
                id="message"
                aria-label="Message"
                placeholder={started ? "Answer, or change a detail" : "Fly from Delhi to Goa on January 9th"}
                value={draft}
                maxLength={2000}
                onChange={(e) => setDraft(e.target.value)}
                autoComplete="off"
                enterKeyHint="send"
                className={`min-w-0 grow bg-transparent px-3 text-base outline-none placeholder:text-muted sm:text-lg ${started ? "min-h-11" : "min-h-14"}`}
              />
              <button
                type="submit"
                className={`${PRIMARY} ${started ? "" : "min-h-12"}`}
                disabled={busy || !draft.trim()}
              >
                Send
              </button>
            </form>
            {!started && (
              <>
                <ul aria-label="Examples" className="mt-2 border-t border-rule pt-2">
                  {EXAMPLES.map(([of, text]) => (
                    <li key={text}>
                      <button
                        type="button"
                        className="flex min-h-11 w-full items-center gap-3 rounded-control px-3 py-2 text-left font-medium hover:bg-mist"
                        onClick={() => void say(text)}
                      >
                        <Icon of={of} className="text-sky" />
                        {text}
                      </button>
                    </li>
                  ))}
                </ul>
                <div className="mt-2 border-t border-rule px-3 pt-3 pb-1.5">
                  <Status health={health} />
                </div>
              </>
            )}
          </div>
        </main>

        {started && (
          <aside className="order-first max-lg:sticky max-lg:top-0 max-lg:z-20 max-lg:shadow-sheet lg:order-none lg:py-5">
            <div className="lg:sticky lg:top-5 lg:space-y-5">
              <Trip domain={domain} known={known} intent={intent} />
              {state && state.bookings.length > 0 && (
                <section aria-labelledby="bookings-heading" className="px-5 max-lg:hidden">
                  <h2 id="bookings-heading" className="font-bold">
                    Sample bookings
                  </h2>
                  <ul className="mt-2 space-y-3 text-sm">
                    {state.bookings.map((b) => (
                      <li key={b.confirmation}>
                        <p className="text-base font-semibold">{b.confirmation}</p>
                        <p className="text-muted">{summary(b.args)}</p>
                      </li>
                    ))}
                  </ul>
                </section>
              )}
            </div>
          </aside>
        )}
      </div>
    </div>
  );
}

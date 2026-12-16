import { type FormEvent, useEffect, useRef, useState } from "react";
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
import { Details, OpenLink, Results, cheapest } from "./Results";
import { Trace, doing } from "./Trace";
import { QuickAnswers, Trip, ask, gaps } from "./Trip";
import { Dot, OUTLINE, key, nameOf, solidKey } from "./ui";

interface Line {
  role: "user" | "agent";
  text: string;
  link?: Link;
  steps?: StepEvent[];
  options?: Fields[]; // what this answer found
}

const EXAMPLES = [
  "Flights from New York to Chicago on March 5th",
  "A hotel in San Diego from March 10th for 3 nights",
  "Italian food in San Jose",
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
  if (!health) return <p className="text-small">{health === null ? OFFLINE : "Connecting to the agent"}</p>;
  return (
    <section aria-label="Live prices">
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-small">
        {[
          ["Flights", health.flights === "travelpayouts" ? "recent prices" : "a search on Aviasales"],
          ["Hotels", health.hotels === "hasdata" ? "live prices" : "a search on Booking.com"],
          ["Restaurants", "sample data"],
        ].map(([name, what]) => (
          <div key={name} className="contents">
            <dt>{name}</dt>
            <dd>{what}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

/** The listing that the agent writes out repeats the rows: keep how many, and what to do while they are open. */
function found(options: Fields[], text: string, open: boolean): string {
  const what = options[0]?.restaurant_name ? "restaurant" : options[0]?.hotel_name ? "hotel" : "flight";
  return `I found ${options.length} ${what}${options.length === 1 ? "" : "s"}. ${open ? text.split("\n").at(-1) : ""}`;
}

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
  const [picked, setPicked] = useState<number | null>(null); // null: the cheapest row
  const [health, setHealth] = useState<Health | null | undefined>(undefined); // undefined: asking
  const sid = useRef<string | null>(null);
  const turn = useRef<HTMLLIElement>(null); // the user's last message
  const box = useRef<HTMLInputElement>(null);

  useEffect(() => {
    agentApi.health().then(setHealth, () => setHealth(null));
  }, []);
  // Each turn starts at the top of the conversation, so a long answer is read from its start.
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
      const text = e.state.pending ? "Check the details, then confirm the booking." : e.text; // the details are below
      setLines((l) => [
        ...l,
        { role: "agent", text, link: e.link, steps: done, options: listed ? e.state.results : undefined },
      ]);
    };
    setLines((l) => [...l, { role: "user", text: said }]);
    setSteps([]);
    setError(null);
    setPicked(null);
    setBusy(true);
    try {
      await work(apply);
    } catch (e) {
      setError(e instanceof ApiError ? `${e.message} Try again.` : OFFLINE);
      return false;
    } finally {
      setBusy(false);
    }
    return true;
  }

  /** `sent` is what the agent reads, when a key says it differently. */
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
    if (!text) return box.current?.focus(); // Send is never disabled: an empty box gets the cursor
    if (busy) return;
    setDraft("");
    void say(text);
  }

  const act = (said: string, call: (id: string) => Promise<AgentEvent[]>) =>
    sid.current && void run(said, async (apply) => (await call(sid.current!)).forEach(apply));
  const choose = (o: Fields, n: number) => act(`Choose ${nameOf(o)}`, (id) => agentApi.select(id, n));

  function startOver() {
    sid.current = null;
    setLines([]);
    setState(null);
    setSteps([]);
    setError(null);
    setDraft("");
    setPicked(null);
  }

  const started = lines.length > 0;
  // The details show as soon as they are read: the reply can take many seconds more.
  const routed = busy ? steps.find((s) => s.step === "route")?.domain : undefined;
  const domain = DOMAINS.includes(routed) ? (routed as Domain) : (state?.domain ?? null);
  const read = busy ? (steps.find((s) => s.step === "extract")?.values as Fields | undefined) : undefined;
  const known: Fields = { ...(domain && state?.slots[domain]), ...read };
  const intent = domain ? state?.intents[domain] : undefined;
  // Options belong to the search that found them: they close once the user has moved on.
  const searching = state?.domain && !state.pending && state.intents[state.domain] === state.searched;
  const listing = searching && state.results.length ? lines.findLastIndex((l) => l.options) : -1;
  const options = lines[listing]?.options ?? [];
  const pick = picked ?? cheapest(options);
  const chosen = options[pick];
  const answered = started && !busy && !error && !state?.pending && lines.at(-1)?.role === "agent";
  const asked = answered ? gaps(intent, known)[0] : undefined;
  const last = lines.at(-1);
  const handoff = last?.role === "agent" && !last.options && Boolean(last.link); // no results: the site's search
  const solid = solidKey({
    busy,
    typed: draft.trim() !== "",
    pending: Boolean(state?.pending),
    open: listing >= 0 || handoff,
    asked: Boolean(asked),
  });
  const lastUser = lines.findLastIndex((l) => l.role === "user");

  return (
    <div className="mx-auto flex h-dvh max-w-260 flex-col px-4 pt-[env(safe-area-inset-top)] pb-[max(1rem,env(safe-area-inset-bottom))]">
      <header className="flex min-h-16 items-center justify-between gap-4 py-2">
        <h1 className="font-semibold">BookingDesk</h1>
        {started && (
          <button type="button" className={OUTLINE} disabled={busy} onClick={startOver}>
            New request
          </button>
        )}
      </header>

      <div className="flex min-h-0 grow flex-col rounded-lg border border-dark lg:grid lg:grid-cols-[15rem_minmax(0,1fr)] lg:grid-rows-1">
        <div
          className={`min-h-0 overflow-y-auto border-dark max-lg:max-h-[50dvh] max-lg:shrink-0 max-lg:border-b lg:border-r ${started ? "" : "max-lg:hidden"}`}
        >
          <Trip domain={domain} known={known} intent={intent} />
        </div>

        <main className="flex min-h-0 grow flex-col">
          <div className="min-h-0 grow overflow-y-auto overscroll-contain px-4 pt-4 lg:px-6 lg:pt-6">
            <div className="pb-4 max-lg:flex max-lg:min-h-full max-lg:flex-col lg:pb-6">
              {!started && (
                <div className="space-y-6">
                  <h2 className="text-title font-semibold text-balance">What do you want to book?</h2>
                  <ul aria-label="Examples">
                    {EXAMPLES.map((text) => (
                      <li key={text}>
                        <button
                          type="button"
                          className="min-h-12 py-2 text-left underline underline-offset-4"
                          onClick={() => void say(text)}
                        >
                          {text}
                        </button>
                      </li>
                    ))}
                  </ul>
                  <Status health={health} />
                </div>
              )}

              <ol
                className="space-y-6 max-lg:flex max-lg:grow max-lg:flex-col"
                aria-live="polite"
                aria-label="Conversation"
              >
                {lines.map((l, i) => {
                  if (l.role === "user")
                    return (
                      <li
                        key={i}
                        ref={i === lastUser ? turn : undefined}
                        className="scroll-mt-4 font-semibold lg:scroll-mt-6"
                      >
                        <span className="sr-only">You: </span>
                        {l.text}
                      </li>
                    );
                  const open = i === listing;
                  const booked = l.steps?.find((s) => s.step === "book")?.confirmation;
                  return (
                    <li key={i} className={`space-y-4 ${open ? "max-lg:flex max-lg:flex-col max-lg:last:grow" : ""}`}>
                      <p className="text-pretty whitespace-pre-line">
                        <span className="sr-only">BookingDesk: </span>
                        {wording(l, open)}
                      </p>
                      {typeof booked === "string" && <p className="text-data font-semibold">{booked}</p>}
                      {open && chosen && (
                        <>
                          <Results options={options} picked={pick} onPick={setPicked} />
                          <p className="text-small">{SOURCES[state!.searched!]}</p>
                          {/* On a phone the key stays directly above the message box, also when the list is short. */}
                          <div className="flex justify-end py-4 max-lg:sticky max-lg:bottom-0 max-lg:order-last max-lg:mt-auto max-lg:-mb-4 max-lg:bg-light">
                            {chosen.link && chosen.site ? (
                              <OpenLink
                                link={{ site: chosen.site, url: chosen.link }}
                                name={nameOf(chosen)}
                                solid={solid === "result" && !handoff}
                              />
                            ) : (
                              <button
                                type="button"
                                className={key(solid === "result" && !handoff)}
                                disabled={busy}
                                aria-label={`Choose ${nameOf(chosen)}`}
                                onClick={() => choose(chosen, pick)}
                              >
                                Choose
                              </button>
                            )}
                          </div>
                        </>
                      )}
                      {l.options && !open && <p className="text-small">{l.options.map(nameOf).join(", ")}</p>}
                      {l.link &&
                        (l.options ? (
                          <OpenLink link={l.link} quiet />
                        ) : (
                          <OpenLink link={l.link} solid={i === lines.length - 1 && solid === "result"} />
                        ))}
                      {i === lines.length - 1 && asked && (
                        <QuickAnswers key={asked} slot={asked} onSay={(text, sent) => void say(text, sent)} />
                      )}
                      {i === lines.length - 1 && <Trace steps={l.steps ?? []} />}
                    </li>
                  );
                })}
                {busy && <li>{doing(steps)}</li>}
              </ol>

              {state?.pending && (
                <section aria-labelledby="confirm-heading" className="mt-6 space-y-4 border-t border-dark pt-4">
                  <h2 id="confirm-heading" className="font-semibold">
                    Confirm this booking
                  </h2>
                  <Details values={state.pending.args} />
                  <p className="text-small">Sample data: nothing real is booked.</p>
                  <div className="flex flex-wrap gap-2">
                    <button
                      type="button"
                      className={key(solid === "confirm")}
                      disabled={busy}
                      onClick={() => act("Confirm booking", (id) => agentApi.confirm(id, true))}
                    >
                      Confirm booking
                    </button>
                    <button
                      type="button"
                      className={OUTLINE}
                      disabled={busy}
                      onClick={() => act("Cancel", (id) => agentApi.confirm(id, false))}
                    >
                      Cancel
                    </button>
                  </div>
                </section>
              )}

              {error && (
                <div role="alert" className="mt-6 space-y-1">
                  <p className="flex items-center gap-2 font-semibold text-error">
                    <Dot error />
                    No answer
                  </p>
                  <p>{error}</p>
                </div>
              )}
            </div>
          </div>

          <form
            onSubmit={send}
            className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-2 gap-y-1 border-t border-dark p-4 sm:grid-cols-[auto_minmax(0,1fr)_auto] lg:px-6"
          >
            <label htmlFor="message" className="col-span-2 max-sm:text-small sm:col-span-1 sm:font-semibold">
              Message
            </label>
            <input
              id="message"
              ref={box}
              value={draft}
              maxLength={2000}
              onChange={(e) => setDraft(e.target.value)}
              autoComplete="off"
              enterKeyHint="send"
              className="min-h-12 min-w-0 rounded-lg border border-dark bg-light px-4"
            />
            <button type="submit" className={key(solid === "send")}>
              Send
            </button>
          </form>
        </main>
      </div>
    </div>
  );
}

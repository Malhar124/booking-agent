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
import { WorldMap, citiesOf } from "./map/Map";
import { QuickAnswers, Trip, ask, gaps } from "./Trip";
import { Dot, OUTLINE, key, nameOf, solidKey } from "./ui";

interface Line {
  role: "user" | "agent";
  text: string;
  link?: Link;
  steps?: StepEvent[];
  options?: Fields[]; // what this answer found
}

// Each example also has its place: the map shows it before the user presses.
const EXAMPLES: { text: string; domain: Domain; known: Fields }[] = [
  {
    text: "Flights from New York to Chicago on March 5th",
    domain: "flight",
    known: { origin_city: "New York", destination_city: "Chicago" },
  },
  {
    text: "A hotel in San Diego from March 10th for 3 nights",
    domain: "hotel",
    known: { destination: "San Diego" },
  },
  { text: "Italian food in San Jose", domain: "restaurant", known: { city: "San Jose" } },
];
const OFFLINE = "The agent is not reachable. Start it with make dev.";
const LOADING = "The language model is loading. It takes up to a minute after a start.";
const FLIGHT_PRICES = "Prices that Aviasales users found in the last 48 hours. The site shows the price now.";
const SOURCES: Record<string, string> = {
  SearchOnewayFlight: FLIGHT_PRICES,
  SearchRoundtripFlights: FLIGHT_PRICES,
  SearchHotel: "Prices from Google Hotels. The site shows the price now.",
  FindRestaurants: "Sample restaurants from the SGD dataset. A booking here is a demo: nothing real is booked.",
};
const GOOGLE_FLIGHTS = "Prices from Google Flights. The site shows the price now.";
const source = (s: AgentState) =>
  s.results[0]?.site === "Google Flights" ? GOOGLE_FLIGHTS : SOURCES[s.searched ?? ""];
const FLIGHTS = { travelpayouts: "recent prices", hasdata: "live prices", link: "a search on Aviasales" };
const TEXT_KEY =
  "min-h-12 font-semibold underline decoration-2 underline-offset-4 hover:decoration-4 disabled:cursor-not-allowed disabled:decoration-2 disabled:decoration-dashed";
const DOMAINS: unknown[] = ["flight", "hotel", "restaurant"] satisfies Domain[];

function Status({ health }: { health: Health | null | undefined }) {
  if (!health) return <p className="text-small">{health === null ? OFFLINE : "Connecting to the agent"}</p>;
  return (
    <section aria-label="Live prices">
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-small">
        {[
          ["Flights", FLIGHTS[health.flights]],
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

/** The listing that the agent writes out repeats the rows: keep how many, what to do while they are
 *  open, and every note (what it changed, what it could not check). */
function found(options: Fields[], text: string, open: boolean): string {
  const what = options[0]?.restaurant_name ? "restaurant" : options[0]?.hotel_name ? "hotel" : "flight";
  const count = `I found ${options.length} ${what}${options.length === 1 ? "" : "s"}.`;
  const next = /^(Open|Choose) one /;
  const said = text.split("\n").filter((l) => !/^\d+\. /.test(l));
  const todo = open ? said.find((l) => next.test(l)) : undefined;
  return said
    .filter((l) => !next.test(l))
    .map((l) => (l === "I found these options:" ? [count, todo].filter(Boolean).join(" ") : l))
    .join("\n");
}

/** What the agent knows for a topic: also what comes from the rest of the trip, and what is not wanted. */
function details(state: AgentState | null, domain: Domain | null): Fields {
  if (!state || !domain) return {};
  const not = Object.entries(state.avoid?.[domain] ?? {}).map(([k, v]) => [k, `Not ${v.join(", ")}`]);
  return {
    ...(domain === state.domain && state.borrowed),
    ...(Object.fromEntries(not) as Fields),
    ...state.slots[domain],
  };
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
  const confirm = useRef<HTMLElement>(null);
  // The example under the pointer. A pressed one stays on the map until the agent has read its cities.
  const [preview, setPreview] = useState<(typeof EXAMPLES)[number] | null>(null);
  const begun = useRef(""); // the start that the last press on a detail put in the box
  const box = useRef<HTMLInputElement>(null);
  const panel = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    let here = true;
    async function check() {
      const now = await agentApi.health().catch(() => null);
      if (!here) return;
      setHealth(now);
      if (now?.model !== "ok") timer = setTimeout(check, 3000); // until the model can answer
    }
    void check();
    return () => {
      here = false;
      clearTimeout(timer);
    };
  }, []);
  // Each turn starts at the top of the conversation, so a long answer is read from its start. A booking
  // to confirm shows its end: every detail is in view above the keys.
  useEffect(() => {
    if (confirm.current)
      confirm.current.scrollIntoView?.({ block: "end" }); // jsdom has none
    else turn.current?.scrollIntoView?.({ block: "start" });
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
      // The details are below. A question leaves the booking waiting, and its answer shows as it is.
      const text = e.text.startsWith("Please confirm.") ? "Check the details, then confirm the booking." : e.text;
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
      // 429: the daily limit of this user, so another try does not help
      setError(e instanceof ApiError ? (e.status === 429 ? e.message : `${e.message} Try again.`) : OFFLINE);
      return false;
    } finally {
      setBusy(false);
      setPreview(null);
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
    setPreview(null);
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

  async function remove() {
    if (!window.confirm("Delete this conversation? You cannot get it back.")) return;
    setBusy(true);
    try {
      await agentApi.remove(sid.current!);
      startOver();
    } catch {
      setError("The conversation was not deleted. Try again.");
    } finally {
      setBusy(false);
    }
  }

  /** A press on a detail starts the message that changes it. It never replaces what the user typed. */
  function change(start: string) {
    if (!draft.trim() || draft === begun.current) {
      setDraft(start);
      begun.current = start;
    }
    box.current?.focus();
  }

  const started = lines.length > 0;
  // The details show as soon as they are read: the reply can take many seconds more.
  const routed = busy ? steps.find((s) => s.step === "route")?.domain : undefined;
  const domain = DOMAINS.includes(routed) ? (routed as Domain) : (state?.domain ?? null);
  const read = busy ? (steps.find((s) => s.step === "extract")?.values as Fields | undefined) : undefined;
  const known: Fields = { ...details(state, domain), ...read };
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
  const onMap = preview && !citiesOf(domain, known).length ? preview : { domain, known };

  return (
    <>
      <WorldMap
        domain={onMap.domain}
        known={onMap.known}
        searching={busy && doing(steps).startsWith("Searching")}
        panel={panel}
      />
      <div
        ref={panel}
        className={`fixed inset-x-0 bottom-0 flex flex-col rounded-t-3xl border-t-2 border-white bg-blue pb-[env(safe-area-inset-bottom)] lg:inset-y-7 lg:right-auto lg:left-7 lg:h-auto lg:w-115 lg:rounded-3xl lg:border-2 lg:pb-0 ${started ? "h-[75dvh] [@media(max-height:40rem)]:max-lg:h-dvh" : "h-[66dvh] [@media(max-height:30rem)]:max-lg:h-dvh"}`}
      >
        <header className="flex min-h-14 items-center justify-between gap-4 px-5 pt-2 lg:px-6 lg:pt-4">
          <h1 className="font-bold">BookingDesk</h1>
          {started && (
            <div className="flex gap-5">
              {state && (
                <button type="button" className={TEXT_KEY} disabled={busy} onClick={() => void remove()}>
                  Delete
                </button>
              )}
              <button type="button" className={TEXT_KEY} disabled={busy} onClick={startOver}>
                New request
              </button>
            </div>
          )}
        </header>
        {started && (
          <div className="px-5 pt-1 pb-4 lg:px-6 lg:pt-3">
            <Trip domain={domain} known={known} intent={intent} onChange={change} />
          </div>
        )}

        <main className="flex min-h-0 grow flex-col">
          <div
            className={`min-h-0 grow overflow-y-auto overscroll-contain border-white px-5 lg:px-6 ${started ? "border-t-2 pt-4" : ""}`}
          >
            <div className="pb-5">
              {!started && (
                <div className="space-y-5 pt-2 lg:space-y-7 lg:pt-8">
                  <h2 className="animate-wipe text-display font-bold tracking-tighter">Where to?</h2>
                  <p className="text-pretty">
                    Ask for a flight, a hotel or a table in your own words. You book flights and hotels on the site that
                    sells them.
                  </p>
                  <ul aria-label="Examples" className="-mx-3 space-y-1">
                    {EXAMPLES.map((x) => (
                      <li key={x.text}>
                        <button
                          type="button"
                          className="min-h-13 w-full rounded-xl px-3 py-2 text-left font-semibold hover:bg-white hover:text-blue active:bg-white active:text-blue"
                          onPointerEnter={(e) => e.pointerType === "mouse" && setPreview(x)}
                          onFocus={() => setPreview(x)}
                          onClick={() => {
                            setPreview(x); // a touch has no hover
                            void say(x.text);
                          }}
                        >
                          {x.text}
                        </button>
                      </li>
                    ))}
                  </ul>
                  <Status health={health} />
                  <p className="text-small">Map: Natural Earth. City positions: GeoNames, CC BY 4.0.</p>
                </div>
              )}

              <ol className="space-y-5" aria-live="polite" aria-label="Conversation">
                {lines.map((l, i) => {
                  if (l.role === "user")
                    return (
                      <li
                        key={i}
                        ref={i === lastUser ? turn : undefined}
                        className="scroll-mt-4 animate-wipe font-semibold"
                      >
                        <span className="sr-only">You: </span>
                        {l.text}
                      </li>
                    );
                  const open = i === listing;
                  const booked = l.steps?.find((s) => s.step === "book")?.confirmation;
                  return (
                    <li key={i} className="space-y-4">
                      <p className="animate-wipe text-pretty whitespace-pre-line">
                        <span className="sr-only">BookingDesk: </span>
                        {wording(l, open)}
                      </p>
                      {typeof booked === "string" && <p className="text-data font-semibold">{booked}</p>}
                      {open && chosen && (
                        <>
                          <Results options={options} picked={pick} onPick={setPicked} />
                          {/* The key stays in view above the message box when the list is long. */}
                          <div className="sticky bottom-0 -mx-5 bg-blue px-5 py-2 lg:-mx-6 lg:px-6">
                            {/* On a phone the selected row can be out of view. The key says the name to a screen reader. */}
                            <p aria-hidden="true" className="truncate pb-1.5 text-small font-semibold lg:hidden">
                              Selected:{" "}
                              {[nameOf(chosen), chosen.price ?? chosen.price_per_night].filter(Boolean).join(", ")}
                            </p>
                            {chosen.link && chosen.site ? (
                              <OpenLink
                                link={{ site: chosen.site, url: chosen.link }}
                                name={nameOf(chosen)}
                                solid={solid === "result" && !handoff}
                              />
                            ) : (
                              <button
                                type="button"
                                className={`${key(solid === "result" && !handoff)} w-full`}
                                disabled={busy}
                                aria-label={`Choose ${nameOf(chosen)}`}
                                onClick={() => choose(chosen, pick)}
                              >
                                Choose
                              </button>
                            )}
                          </div>
                          <p className="text-small">{source(state!)}</p>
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
                {busy && (
                  <li className="space-y-3">
                    <p>{doing(steps)}</p>
                    <span aria-hidden="true" className="block h-1 overflow-hidden rounded-full">
                      <span className="block h-full w-1/4 animate-run rounded-full bg-white" />
                    </span>
                  </li>
                )}
              </ol>

              {state?.pending && (
                <section
                  ref={confirm}
                  aria-labelledby="confirm-heading"
                  className="mt-5 animate-wipe space-y-4 border-t-2 border-white pt-4"
                >
                  <h2 id="confirm-heading" className="font-semibold">
                    Confirm this booking
                  </h2>
                  <Details values={state.pending.args} />
                  <p className="text-small">Sample data: nothing real is booked.</p>
                  {/* In view on a phone too, where the details are longer than the room. With a gap of 2 they wrap at 320 px. */}
                  <div className="sticky bottom-0 -mx-5 flex flex-wrap gap-1.5 bg-blue px-5 py-2 lg:-mx-6 lg:px-6">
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
                <div role="alert" className="mt-5 animate-wipe space-y-1 rounded-xl bg-white p-4 text-blue">
                  <p className="flex items-center gap-2 font-semibold text-error">
                    <Dot error />
                    No answer
                  </p>
                  <p>{error}</p>
                </div>
              )}
            </div>
          </div>

          <form onSubmit={send} className="px-4 pt-3 pb-4 lg:px-5 lg:pb-5">
            <p role="status" className="px-1 text-small not-empty:pb-2">
              {health?.model === "down" && LOADING}
            </p>
            <label htmlFor="message" className="block px-1 pb-1.5 text-small font-semibold">
              Message
            </label>
            <div className="flex items-center gap-2 rounded-2xl border-2 border-white p-1.5 has-[input:focus-visible]:outline-3 has-[input:focus-visible]:outline-offset-0">
              <input
                id="message"
                ref={box}
                value={draft}
                maxLength={2000}
                onChange={(e) => setDraft(e.target.value)}
                autoComplete="off"
                enterKeyHint="send"
                className="min-h-12 min-w-0 grow bg-blue px-3 outline-none"
              />
              <button type="submit" className={key(solid === "send")}>
                Send
              </button>
            </div>
          </form>
        </main>
      </div>
    </>
  );
}

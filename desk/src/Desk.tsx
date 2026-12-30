import { type FormEvent, useEffect, useRef, useState } from "react";
import {
  ApiError,
  type Health,
  type Offer,
  type Plan,
  type RunEvent,
  type Trip,
  type TripView,
  agentApi,
  streamRun,
} from "./api";
import { Bookings } from "./Bookings";
import { usePage } from "./Info";
import { Part } from "./PlanView";
import { Plans } from "./Plans";
import { Profile, Trips } from "./Profile";
import type { Ask } from "./Sources";
import { type Example, MessageForm, OFFLINE, SOON, Start } from "./Start";
import { QuickAnswers } from "./Trip";
import { type Change, TripPanel } from "./TripPanel";
import { WorldMap } from "./map/Map";
import { Alert, BLOCK, Dot, Fold, OUTLINE, Panel, TEXT_KEY, solidKey } from "./ui";

/** One message and what the agent did with it. */
interface Run {
  said: string;
  steps: { n: number; done: boolean; text: string }[];
  early?: Offer; // a flight that is there before the hotel
  question?: { field: string | null; text: string };
  plan?: Plan;
  stopped?: boolean;
  late?: boolean;
  open?: number;
}

const MONTH = SOON.split(" ")[0]!;
const EXAMPLES: Example[] = [
  {
    text: `Delhi to Goa in ${MONTH} for 3 nights, 2 people, flight and hotel under ₹45,000`,
    domain: "flight",
    known: { origin_city: "Delhi", destination_city: "Goa" },
  },
  {
    text: `A nonstop flight from Mumbai to Goa on ${SOON}, under ₹6,000`,
    domain: "flight",
    known: { origin_city: "Mumbai", destination_city: "Goa" },
  },
  {
    text: `A hotel in Goa from ${SOON} for 3 nights, near the beach`,
    domain: "hotel",
    known: { destination: "Goa" },
  },
];
const INTRO = "Say where, when and your limits. I compare days, find a flight and a hotel, and check each limit.";
const AGAIN = "Search with the new details";
const ASKS = { live: "Check the live price", sellers: "Show other sellers" };
/** What a run was for, in the words of the page. */
const titleOf = (input: string) => ASKS[input.slice(1) as Ask] ?? (input || AGAIN);
const LOST = "The agent has not kept this trip. Send your request again.";
const POLL_MS = 2000; // between two questions about a run that this page did not start
export const KEPT = "bookingdesk-trip"; // in the session storage: a reload shows the same trip
const ASKED: Record<string, string> = { date: "departure_date", nights: "number_of_days" }; // the quick answers

/** The run after one more event. */
function next(run: Run, e: RunEvent): Run {
  switch (e.type) {
    case "step":
      return { ...run, steps: [...run.steps.filter((s) => s.n !== e.n), e] };
    case "option":
      return { ...run, early: e.offer };
    case "question":
      return { ...run, question: e };
    case "plan":
      return { ...run, plan: e.plan, stopped: e.stopped, late: e.late, open: e.open };
    default:
      return run;
  }
}

/** A trip that looks only for a hotel has one place on the map. */
function places(trip: Trip | null): Pick<Example, "domain" | "known"> {
  const city = (f: Trip["origin"]) => (f ? String(f.value) : "");
  if (trip?.hotel && !trip.flight) return { domain: "hotel", known: { destination: city(trip.destination) } };
  return { domain: "flight", known: { origin_city: city(trip?.origin), destination_city: city(trip?.destination) } };
}

function Steps({ steps }: { steps: Run["steps"] }) {
  return (
    <ol aria-label="Steps" className="space-y-line text-small">
      {steps.map((s) => (
        <li key={s.n} className="flex items-baseline gap-near">
          <Dot filled={s.done} />
          <span>{s.text}</span>
        </li>
      ))}
    </ol>
  );
}

/** One request, one plan: the agent searches the whole trip. */
export function Desk(props: { health: Health | null | undefined; account?: { email: string; onOut: () => void } }) {
  const { health, account } = props;
  const [trip, setTrip] = useState<Trip | null>(null);
  const [runs, setRuns] = useState<Run[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [preview, setPreview] = useState<Example | null>(null);
  const tid = useRef<string | null>(null);
  const runId = useRef<number | null>(null); // the one that Stop ends
  const turn = useRef<HTMLLIElement>(null); // the user's last message
  const box = useRef<HTMLInputElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const here = useRef(true); // false: this page is gone
  // Grows when another chat takes the page. What still comes for the one before is then not shown.
  const chat = useRef(0);
  const page = usePage(); // over the chat: its search and its draft go on
  const profile = page === "profile";

  function keep(id: string | null) {
    tid.current = id;
    if (id) sessionStorage.setItem(KEPT, id);
    else sessionStorage.removeItem(KEPT);
  }

  function show(view: TripView) {
    keep(view.trip_id);
    setTrip(view.trip);
    setRuns(view.runs.map((r) => r.events.reduce(next, { said: titleOf(r.input), steps: [] })));
  }

  /** The page is free for another chat. A search of this one goes on at the agent, which saves it. */
  function leave() {
    runId.current = null;
    setBusy(false);
    setError(null);
    setPreview(null);
    return ++chat.current;
  }

  /** Shows a saved trip. While its run works, the page asks for the next steps. */
  async function open(view: TripView) {
    const mine = leave();
    show(view);
    if (!view.busy) return;
    setBusy(true);
    try {
      while (view.busy) {
        runId.current = view.runs.at(-1)?.run_id ?? null;
        await new Promise((done) => setTimeout(done, POLL_MS));
        if (!here.current || chat.current !== mine) return;
        view = await agentApi.trip(view.trip_id);
        if (chat.current !== mine) return;
        show(view);
      }
    } catch (e) {
      if (chat.current === mine) failed(e);
    } finally {
      if (chat.current === mine) {
        runId.current = null;
        setBusy(false);
      }
    }
  }

  /** From the list of chats. The list stays until the chat is here. */
  async function reopen(id: string) {
    if (id !== tid.current) void open(await agentApi.trip(id));
    if (location.hash) location.hash = "";
  }

  useEffect(() => {
    here.current = true;
    const id = sessionStorage.getItem(KEPT);
    if (id)
      agentApi
        .trip(id)
        .then((view) => {
          if (here.current && !turn.current) void open(view); // else the user was faster
        })
        .catch((e: unknown) => e instanceof ApiError && e.status === 404 && sessionStorage.removeItem(KEPT));
    return () => {
      here.current = false;
    };
  }, []);
  // Each turn starts at the top of the conversation, so a long answer is read from its start. The same
  // when the page over it closes.
  useEffect(() => {
    turn.current?.scrollIntoView?.({ block: "start" }); // jsdom has none
  }, [runs.length, page]);

  /** null: search again for the trip as it is now. */
  async function search(message: string | null, question: { about?: Ask; plan?: number } = {}) {
    setRuns((all) => [...all, { said: question.about ? ASKS[question.about] : (message ?? AGAIN), steps: [] }]);
    setError(null);
    setBusy(true);
    const mine = chat.current;
    try {
      for await (const e of streamRun(message, tid.current, question)) {
        if (chat.current !== mine) continue;
        if (e.type === "trip") {
          keep(e.trip_id);
          runId.current = e.run_id;
          setTrip(e.trip);
        } else setRuns((all) => [...all.slice(0, -1), next(all.at(-1)!, e)]);
      }
    } catch (e) {
      if (chat.current !== mine) return;
      failed(e);
      if (message) setDraft((d) => d || message);
    } finally {
      if (chat.current === mine) {
        runId.current = null;
        setBusy(false);
        setPreview(null);
      }
    }
  }

  function failed(e: unknown) {
    const lost = e instanceof ApiError && e.status === 404;
    if (lost) keep(null); // the next message starts a new trip
    if (lost) return setError(LOST);
    if (!(e instanceof ApiError)) return setError(OFFLINE);
    // 401: logged out. 429: the daily limit of this user. Another try does not help
    setError([401, 429].includes(e.status) ? e.message : `${e.message} Try again.`);
  }

  function say(text: string) {
    if (!busy) void search(text);
  }

  function send(ev: FormEvent) {
    ev.preventDefault();
    const text = draft.trim();
    if (!text) return box.current?.focus(); // Send is never disabled: an empty box gets the cursor
    if (busy) return;
    setDraft("");
    say(text);
  }

  /** Save the fields of one editor, then search. A refused value stays in the editor with its reason. */
  async function save(changes: Change[]) {
    const mine = chat.current;
    for (const [field, value] of changes) {
      const { trip } = await agentApi.change(tid.current!, field, value);
      if (chat.current !== mine) return; // no paid search for a chat that is not on the page
      setTrip(trip);
    }
    void search(null);
  }

  /** The same, from a key with no editor that could show the reason. */
  function compare(changes: Change[]) {
    save(changes).catch(failed);
  }

  function startOver() {
    leave();
    keep(null);
    setTrip(null);
    setRuns([]);
    setDraft("");
  }

  async function remove() {
    if (!window.confirm("Delete this trip? You cannot get it back.")) return;
    const mine = chat.current;
    setBusy(true);
    try {
      await agentApi.remove(tid.current!);
      if (chat.current === mine) startOver();
    } catch {
      if (chat.current !== mine) return;
      setError("The trip was not deleted. Try again.");
      setBusy(false);
    }
  }

  const started = runs.length > 0;
  const last = runs.at(-1);
  const asked = !busy && last?.question?.field ? ASKED[last.question.field] : undefined;
  const solid = solidKey({
    busy,
    typed: draft.trim() !== "",
    open: Boolean(last?.plan),
    asked: Boolean(asked),
  });
  const onMap = preview ?? places(trip);

  return (
    <>
      <WorldMap
        domain={onMap.domain}
        known={onMap.known}
        searching={busy && Boolean(last?.steps.length)}
        panel={panel}
      />
      <Panel
        at={panel}
        tall={started || Boolean(page)}
        keys={
          page ? (
            <a href="#" className={TEXT_KEY}>
              Back
            </a>
          ) : (
            <>
              {started && trip && tid.current && (
                <button type="button" className={TEXT_KEY} disabled={busy} onClick={() => void remove()}>
                  Delete
                </button>
              )}
              {started && (
                <button type="button" className={TEXT_KEY} disabled={busy} onClick={startOver}>
                  New trip
                </button>
              )}
              {!started && (
                <a href="#bookings" className={TEXT_KEY}>
                  Bookings
                </a>
              )}
              <a href="#profile" className={TEXT_KEY}>
                Profile
              </a>
            </>
          )
        }
        top={!page && started && trip && <TripPanel trip={trip} onSave={save} />}
        foot={
          !page && <MessageForm box={box} draft={draft} solid={solid === "send"} onDraft={setDraft} onSubmit={send} />
        }
      >
        {profile && (
          <Profile
            account={
              account && {
                email: account.email,
                onOut: () => {
                  keep(null); // the next user of this computer does not get it
                  location.hash = "";
                  account.onOut();
                },
              }
            }
            days={health?.keep_days}
            open={tid.current}
            onOpen={reopen}
            onGone={(id) => id === tid.current && startOver()}
          />
        )}
        {page === "bookings" && <Bookings shared={!account} />}
        {!page && !started && (
          <Start
            examples={EXAMPLES}
            health={health}
            intro={INTRO}
            onPreview={setPreview}
            onSay={(x) => say(x.text)}
            bookings={Boolean(health)}
          >
            {health && <Trips onOpen={(id) => void reopen(id).catch(failed)} />}
          </Start>
        )}
        {/* Hidden and not gone: the plan that is open stays open. */}
        <ol hidden={Boolean(page)} className="space-y-part" aria-live="polite" aria-label="Conversation">
          {runs.map((r, i) => {
            const now = i === runs.length - 1;
            return (
              <li
                key={i}
                ref={now ? turn : undefined}
                className="scroll-mt-part space-y-part border-white not-last:border-b-2 not-last:pb-part"
              >
                <p className="animate-wipe font-semibold">
                  <span className="sr-only">You: </span>
                  {r.said}
                </p>
                {now && busy && (
                  <>
                    {r.steps.length > 0 ? <Steps steps={r.steps} /> : <p>Reading your message</p>}
                    <span aria-hidden="true" className="block h-1 overflow-hidden rounded-full">
                      <span className="block h-full w-1/4 animate-run rounded-full bg-white" />
                    </span>
                    {r.early && (
                      <div className={`${BLOCK} animate-wipe`}>
                        <Part offer={r.early} people={Number(trip?.people?.value ?? 1)} />
                      </div>
                    )}
                    <button
                      type="button"
                      className={OUTLINE}
                      onClick={() => runId.current !== null && void agentApi.stop(runId.current).catch(() => {})}
                    >
                      Stop
                    </button>
                  </>
                )}
                {r.question && <p className="animate-wipe text-pretty">{r.question.text}</p>}
                {now && asked && <QuickAnswers key={asked} slot={asked} onSay={say} />}
                {r.stopped && (
                  <p>{r.late ? "The search took too long." : "You stopped the search."} This is what I had.</p>
                )}
                {/* No plan, and no question about a detail: the trip can be searched as it is. */}
                {now && !busy && !error && !r.plan && !r.question?.field && (
                  <>
                    {!r.question && <p>This search stopped before it had an answer.</p>}
                    <button type="button" className={OUTLINE} onClick={() => void search(null)}>
                      Search again
                    </button>
                  </>
                )}
                {r.plan && now && trip && (
                  <Plans
                    plan={r.plan}
                    open={r.open}
                    onAsk={(about, plan) => void search(null, { about, plan })}
                    trip={trip}
                    busy={busy}
                    onAgain={() => void search(null)}
                    onSave={compare}
                  />
                )}
                {r.plan && !now && (
                  <p className="text-small">
                    {[r.plan.flight, r.plan.hotel]
                      .flatMap((o) => (o ? (o.option.hotel_name ?? o.option.airlines) : []))
                      .join(", ") || "I found nothing for this trip."}
                  </p>
                )}
                {r.plan && now && r.steps.length > 0 && (
                  <Fold title="How I found this" small>
                    <Steps steps={r.steps} />
                  </Fold>
                )}
              </li>
            );
          })}
        </ol>

        {error && !page && (
          <div className="not-first:mt-part">
            <Alert title="No answer">{error}</Alert>
          </div>
        )}
      </Panel>
    </>
  );
}

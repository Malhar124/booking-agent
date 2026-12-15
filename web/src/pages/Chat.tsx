import { type FormEvent, useRef, useState } from "react";
import { type AgentEvent, type AgentState, type Fields, type StepEvent, agentApi, streamChat } from "@/api/agent";
import { ApiError } from "@/api/client";
import { AgentTrace, fields } from "@/components/AgentTrace";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

interface Line {
  role: "user" | "agent";
  text: string;
}

const EXAMPLES = [
  "Find Italian food in San Jose",
  "I need a hotel in San Diego",
  "Search one-way flights from New York to Chicago on March 5th",
];
const NAME_KEYS = ["restaurant_name", "hotel_name", "airlines"];
const nameOf = (o: Fields) => o[NAME_KEYS.find((k) => k in o) ?? ""] ?? "this option";

function Details({ values }: { values: Fields }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-sm">
      {Object.entries(values).map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted-foreground">{k.replaceAll("_", " ")}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export default function Chat() {
  const [lines, setLines] = useState<Line[]>([]);
  const [state, setState] = useState<AgentState | null>(null);
  const [steps, setSteps] = useState<StepEvent[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const sid = useRef<string | null>(null);

  function apply(e: AgentEvent) {
    if (e.type === "step") return setSteps((s) => [...s, e]);
    if (e.session_id) sid.current = e.session_id;
    setState(e.state);
    setLines((l) => [...l, { role: "agent", text: e.text }]);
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
    <div className="grid grid-cols-1 gap-x-10 gap-y-8 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <section aria-labelledby="page-heading" className="space-y-5">
        <div className="space-y-1">
          <h1 id="page-heading" className="text-2xl font-bold">
            BookingDesk
          </h1>
          <p className="max-w-prose text-sm text-muted-foreground">
            Book a restaurant, a hotel or a flight. The local model reads every value from your words, Gemma plans the
            next step, and nothing is booked until you confirm.
          </p>
        </div>

        {lines.length === 0 && (
          <ul className="flex flex-wrap gap-2" aria-label="Examples">
            {EXAMPLES.map((x) => (
              <li key={x}>
                <Button
                  variant="outline"
                  size="sm"
                  className="h-auto min-h-7 py-1 text-left whitespace-normal"
                  onClick={() => setDraft(x)}
                >
                  {x}
                </Button>
              </li>
            ))}
          </ul>
        )}

        <ol className="space-y-3" aria-live="polite" aria-label="Conversation">
          {lines.map((l, i) => (
            <li
              key={i}
              className={cn(
                "max-w-[85%] rounded-md px-3 py-2 text-sm whitespace-pre-line",
                l.role === "user" ? "ml-auto bg-primary text-primary-foreground" : "border bg-card",
              )}
            >
              <span className="sr-only">{l.role === "user" ? "You: " : "BookingDesk: "}</span>
              {l.text}
            </li>
          ))}
        </ol>

        {options.length > 0 && (
          <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" aria-label="Options">
            {options.map((o, i) => (
              <li key={i} className="space-y-3 rounded-md border bg-card p-3">
                <p className="font-semibold">{nameOf(o)}</p>
                <Details values={Object.fromEntries(Object.entries(o).filter(([k]) => !NAME_KEYS.includes(k)))} />
                <Button
                  size="sm"
                  variant="outline"
                  disabled={busy}
                  onClick={() => act(`Choose ${nameOf(o)}`, (id) => agentApi.select(id, i))}
                >
                  Choose {nameOf(o)}
                </Button>
              </li>
            ))}
          </ul>
        )}

        {state?.pending && (
          <section
            aria-label="Confirm this booking"
            className="space-y-3 rounded-md border-2 border-primary bg-card p-4"
          >
            <h2 className="font-bold">Confirm this booking</h2>
            <Details values={state.pending.args} />
            <p className="text-sm text-muted-foreground">Nothing is booked until you confirm.</p>
            <div className="flex gap-2">
              <Button disabled={busy} onClick={() => act("Confirm booking", (id) => agentApi.confirm(id, true))}>
                Confirm booking
              </Button>
              <Button
                variant="outline"
                disabled={busy}
                onClick={() => act("Cancel", (id) => agentApi.confirm(id, false))}
              >
                Cancel
              </Button>
            </div>
          </section>
        )}

        {error && (
          <div role="alert" className="rounded-md border border-destructive/40 bg-card p-3 text-sm">
            <p className="font-semibold text-destructive">No answer</p>
            <p>{error}</p>
          </div>
        )}

        <form onSubmit={send} className="flex items-end gap-2">
          <div className="grow space-y-1">
            <Label htmlFor="message">Message</Label>
            <Input
              id="message"
              value={draft}
              maxLength={2000}
              onChange={(e) => setDraft(e.target.value)}
              autoComplete="off"
            />
          </div>
          <Button type="submit" disabled={busy || !draft.trim()}>
            Send
          </Button>
        </form>
      </section>

      <aside className="space-y-8">
        <AgentTrace steps={steps} busy={busy} />
        {state && state.bookings.length > 0 && (
          <section aria-label="Bookings" className="space-y-2">
            <h2 className="text-lg font-bold">Bookings</h2>
            <ul className="space-y-2 text-sm">
              {state.bookings.map((b) => (
                <li key={b.confirmation} className="rounded-md border bg-card p-3">
                  <p className="font-semibold">{b.confirmation}</p>
                  <p className="text-muted-foreground">{fields(b.args)}</p>
                </li>
              ))}
            </ul>
          </section>
        )}
      </aside>
    </div>
  );
}

// What both pages share: the first screen, the message box, and the health of the agent.
import { type FormEvent, type ReactNode, type RefObject, useEffect, useState } from "react";
import { type Domain, type Fields, type Health, agentApi } from "./api";
import { Links } from "./Info";
import { isoDay, sayDate } from "./Trip";
import { key } from "./ui";

/** Each example also has its place: the map shows it before the user presses. */
export interface Example {
  text: string;
  domain: Domain;
  known: Fields;
}

export const SOON = sayDate(isoDay(30)); // far enough to plan, and near enough for the recent prices
export const OFFLINE = "BookingDesk does not answer. Check your connection, or try again in a minute.";
const FLIGHTS = { travelpayouts: "recent prices", hasdata: "live prices", link: "a search on Aviasales" };

/** undefined: asking. null: no answer. It asks again until the agent can work. */
export function useHealth(): Health | null | undefined {
  const [health, setHealth] = useState<Health | null | undefined>(undefined);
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
  return health;
}

function Status({ health }: { health: Health | null | undefined }) {
  if (!health) return <p className="text-small">{health === null ? OFFLINE : "Connecting to the agent"}</p>;
  return (
    <section aria-label="Live prices">
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1 text-small">
        {[
          ["Flights", FLIGHTS[health.flights]],
          ["Hotels", health.hotels === "hasdata" ? "live prices" : "a search on Booking.com"],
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

export function Start(props: {
  examples: Example[];
  health: Health | null | undefined;
  intro?: string;
  onPreview: (x: Example) => void;
  onSay: (x: Example) => void;
  children?: ReactNode;
}) {
  const { examples, health, onPreview, onSay } = props;
  const { intro = "Ask for a flight or a hotel in your own words. You book it on the site that sells it." } = props;
  return (
    <div className="space-y-5 pt-2 lg:space-y-7 lg:pt-8">
      <h2 className="animate-wipe text-display font-bold tracking-tighter">Where to?</h2>
      <p className="text-pretty">{intro}</p>
      <ul aria-label="Examples" className="-mx-3 space-y-1">
        {examples.map((x) => (
          <li key={x.text}>
            <button
              type="button"
              className="min-h-13 w-full rounded-xl px-3 py-2 text-left font-semibold hover:bg-white hover:text-blue active:bg-white active:text-blue"
              onPointerEnter={(e) => e.pointerType === "mouse" && onPreview(x)}
              onFocus={() => onPreview(x)}
              onClick={() => {
                onPreview(x); // a touch has no hover
                onSay(x);
              }}
            >
              {x.text}
            </button>
          </li>
        ))}
      </ul>
      {props.children}
      <Status health={health} />
      {health?.planner !== "classic" && <Links />}
      <p className="text-small">Map: Natural Earth. City positions: GeoNames, CC BY 4.0.</p>
    </div>
  );
}

export function MessageForm(props: {
  box: RefObject<HTMLInputElement | null>;
  draft: string;
  status?: string;
  solid: boolean;
  onDraft: (text: string) => void;
  onSubmit: (e: FormEvent) => void;
}) {
  return (
    <form onSubmit={props.onSubmit} className="px-4 pt-3 pb-4 lg:px-5 lg:pb-5">
      <p role="status" className="px-1 text-small not-empty:pb-2">
        {props.status}
      </p>
      <label htmlFor="message" className="block px-1 pb-1.5 text-small font-semibold">
        Message
      </label>
      <div className="flex items-center gap-2 rounded-2xl border-2 border-white p-1.5 has-[input:focus-visible]:outline-3 has-[input:focus-visible]:outline-offset-0">
        <input
          id="message"
          ref={props.box}
          value={props.draft}
          maxLength={2000}
          onChange={(e) => props.onDraft(e.target.value)}
          autoComplete="off"
          enterKeyHint="send"
          className="min-h-12 min-w-0 grow bg-blue px-3 outline-none"
        />
        <button type="submit" className={key(props.solid)}>
          Send
        </button>
      </div>
    </form>
  );
}

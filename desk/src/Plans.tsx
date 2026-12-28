import { useState } from "react";
import { COSTS, type Cost, type Plan, type Trip } from "./api";
import { PlanView } from "./PlanView";
import type { Ask } from "./Sources";
import { type Change, rupees } from "./TripPanel";
import { OUTLINE, ROW, TEXT_KEY } from "./ui";

const WORTH: [Cost, string][] = [
  ["stop", "One stop less, for each traveller"],
  ["rating", "A hotel rated 1 point higher, for a night"],
  ["wish", "A hotel with your wish, for a night"],
];

/** What the user pays for a better plan. The agent then compares the same offers again. */
function Priorities({ trip, onSave }: { trip: Trip; onSave: (changes: Change[]) => void }) {
  const before = (c: Cost) => Number(trip.costs?.[c]?.value ?? COSTS[c]);
  const [now, setNow] = useState({ stop: before("stop"), rating: before("rating"), wish: before("wish") });
  const asked = WORTH.filter(([c]) =>
    c === "stop" ? trip.flight || !trip.hotel : c === "rating" || trip.prefer?.length,
  );
  const changes = asked.filter(([c]) => now[c] !== before(c)).map(([c]): Change => [`cost_${c}`, now[c]]);
  return (
    <details>
      <summary className={TEXT_KEY}>What matters to you</summary>
      <div className="space-y-part">
        <p>How much more do you pay for these?</p>
        {asked.map(([c, label]) => (
          <label key={c} className="block text-small">
            <span className="flex justify-between gap-part">
              {label}
              <span className="font-semibold">{rupees(now[c])}</span>
            </span>
            <input
              type="range"
              min={0}
              max={6000}
              step={250}
              value={now[c]}
              aria-valuetext={rupees(now[c])}
              onChange={(e) => setNow({ ...now, [c]: Number(e.target.value) })}
              className="h-key w-full"
            />
          </label>
        ))}
        {changes.length > 0 && (
          <button type="button" className={`${OUTLINE} w-full`} onClick={() => onSave(changes)}>
            Compare again
          </button>
        )}
      </div>
    </details>
  );
}

/** Up to three plans. The keys choose the one that is open. */
export function Plans(props: {
  plan: Plan;
  open?: number; // the plan that shows first
  trip: Trip;
  busy: boolean;
  onAgain: () => void;
  onSave: (changes: Change[]) => void;
  onAsk: (what: Ask, plan: number) => void;
}) {
  const { plan, open = 0, trip, busy, onAgain, onSave, onAsk } = props;
  const all = [plan, ...(plan.others ?? [])];
  const [picked, setPicked] = useState(open < all.length ? open : 0);
  const cost = (p: Plan) => p.total ?? p.flight?.price ?? null;
  return (
    <div className="space-y-part">
      {plan.news && <p className="animate-wipe font-semibold text-pretty">{plan.news}</p>}
      {all.length > 1 && (
        <div role="group" aria-label="Plans" className="flex flex-wrap gap-near">
          {all.map((p, n) => (
            <button
              key={n}
              type="button"
              aria-pressed={n === picked}
              onClick={() => setPicked(n)}
              className={`${ROW} grow basis-28 aria-pressed:bg-white aria-pressed:text-blue`}
            >
              <span className="block text-small">{p.label}</span>
              <span className="block font-semibold">{cost(p) === null ? "" : rupees(cost(p)!)}</span>
            </button>
          ))}
        </div>
      )}
      <PlanView plan={all[picked]!} trip={trip} busy={busy} onAgain={onAgain} onAsk={(what) => onAsk(what, picked)} />
      {all.length > 1 && !busy && <Priorities trip={trip} onSave={onSave} />}
    </div>
  );
}

import type { Offer, Plan } from "./api";
import { rupees } from "./TripPanel";
import { OUTLINE } from "./ui";

/** Where the app looked, and where it did not. A plan from before this list has none. */
export function Sources({ plan }: { plan: Plan }) {
  if (!plan.checked?.length) return null;
  return (
    <section aria-label="Sources" className="text-small">
      <p>
        Checked: {plan.checked.join(", ")}. Not checked: {plan.unchecked?.join(", ")}.
      </p>
      <p>
        “Cheapest” is the cheapest of the sources that I checked. No seller can change the order, and BookingDesk earns
        no commission.
      </p>
    </section>
  );
}

export function Key(props: { text: string; cost: string; onClick: () => void }) {
  return (
    <div className="space-y-line">
      <button type="button" className={`${OUTLINE} w-full`} onClick={props.onClick}>
        {props.text}
      </button>
      <p className="text-small">{props.cost}</p>
    </div>
  );
}

/** What the user can ask about the flight of the plan. Each key says what it costs before it is used. */
export function FlightKeys(props: { flight: Offer; expired: boolean; plan: Plan; onAsk: (what: Ask) => void }) {
  const { flight, expired, plan, onAsk } = props;
  if (flight.source !== "Google Flights" || expired) {
    return <Key text="Check live price" cost="This uses 1 paid search." onClick={() => onAsk("live")} />;
  }
  if (plan.sellers) return null;
  const most = flight.nights > 0 ? 3 : 2;
  return <Key text="Other sellers" cost={`This uses up to ${most} paid searches.`} onClick={() => onAsk("sellers")} />;
}

export type Ask = "live" | "sellers";

export function SellerList({ sellers }: { sellers: NonNullable<Plan["sellers"]> }) {
  return (
    <section aria-label="Sellers" className="space-y-line">
      <h3 className="font-semibold">{sellers.note}</h3>
      {sellers.back && <p className="text-small">{sellers.back}</p>}
      <ul className="text-small">
        {sellers.found.map((s) => (
          <li key={s.name} className="flex justify-between gap-part py-line">
            <span className="min-w-0 break-words">{s.name}</span>
            <span className="font-semibold">{s.price === null ? "Price not given" : rupees(s.price)}</span>
          </li>
        ))}
      </ul>
      {sellers.found.length > 0 && (
        <p className="text-small">Prices from Google Flights. The link of the flight opens it.</p>
      )}
    </section>
  );
}

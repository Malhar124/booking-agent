import { Fragment, type ReactNode } from "react";
import { type Fields, type Link, isSafe } from "./api";
import { HANDOFF, inOrder, label, nameOf, shown } from "./ui";

export function Details({ values }: { values: Fields }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5">
      {inOrder(Object.keys(values)).map((k) => (
        <Fragment key={k}>
          <dt className="text-muted">{label(k)}</dt>
          <dd className="font-semibold break-words">{shown(k, values[k]!)}</dd>
        </Fragment>
      ))}
    </dl>
  );
}

/** A link to the site that books. It opens a new tab and tells that page nothing about this one. */
export function OpenLink({ link, name, quiet }: { link: Link; name?: string; quiet?: boolean }) {
  if (!isSafe(link.url)) return null;
  const text = `${quiet ? "See more" : "Open"} on ${link.site}`;
  return (
    <a
      href={link.url}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={`${text}${name ? `: ${name}` : ""}, opens in a new tab`}
      className={
        quiet
          ? "inline-flex min-h-11 items-center font-semibold underline decoration-2 underline-offset-4 hover:text-sky"
          : HANDOFF
      }
    >
      {text}
    </a>
  );
}

/** The number in "1,120 USD" or "$189", to compare the prices of one search. */
const amount = (o: Fields) => Number((o.price ?? o.price_per_night ?? "").replace(/[^\d.]/g, "")) || Infinity;

/** The index of the one cheapest option, or -1: a tie or a single price is not worth a mark. */
export function cheapest(options: Fields[]): number {
  const prices = options.map(amount);
  const low = Math.min(...prices);
  const priced = prices.filter(Number.isFinite).length;
  return priced > 1 && prices.filter((p) => p === low).length === 1 ? prices.indexOf(low) : -1;
}

/** One leg: when it leaves, and a dot on the line for each stop. The API gives no arrival time, and
 * no stops for the way back: that line is dotted. */
function Leg({ time, from, to, stops }: { time: string; from?: string; to?: string; stops?: string }) {
  const n = Math.min(Number(stops) || 0, 3);
  return (
    <div className="grid grid-cols-[auto_minmax(2.5rem,1fr)_auto] items-center gap-x-3">
      <p className="text-3xl leading-none font-bold tracking-tight">{time}</p>
      <span aria-hidden="true" className="relative flex h-3 items-center justify-evenly">
        <span className={`absolute inset-x-0 border-t-2 border-ink/25 ${stops === undefined ? "border-dotted" : ""}`} />
        {Array.from({ length: n }, (_, i) => (
          <span key={i} className="relative size-2.5 rounded-full border-2 border-ink bg-white" />
        ))}
      </span>
      <p className="text-right font-semibold">{to ?? "Arrival"}</p>
      <p className="col-span-2 mt-1 text-sm text-muted">{from}</p>
      <p className="mt-1 text-right text-sm text-muted">
        {stops === undefined
          ? "Stops: see site"
          : stops === "0"
            ? "Nonstop"
            : `${stops} ${stops === "1" ? "stop" : "stops"}`}
      </p>
    </div>
  );
}

function Body({ option: o, trip }: { option: Fields; trip: Fields }) {
  if (o.outbound_departure_time) {
    const { origin_city: from, destination_city: to } = trip;
    return (
      <>
        <h3 className="font-semibold">{nameOf(o)}</h3>
        <Leg time={o.outbound_departure_time} from={from} to={to} stops={o.number_stops} />
        {o.inbound_departure_time && <Leg time={o.inbound_departure_time} from={to} to={from} />}
      </>
    );
  }
  const good = [o.has_live_music === "True" && "live music", o.serves_alcohol === "True" && "serves alcohol"];
  const facts = [o.cuisine, o.star_rating && `${o.star_rating} stars`, ...good].filter(Boolean);
  return (
    <>
      <h3 className="text-xl leading-tight font-bold tracking-tight text-balance">{nameOf(o)}</h3>
      {o.rating && <p>Rated {o.rating}</p>}
      {facts.length > 0 && <p>{facts.join(", ")}</p>}
      {(o.street_address || o.phone_number) && (
        <p className="text-sm text-muted">
          {o.street_address}
          {o.phone_number && <span className="block">{o.phone_number}</span>}
        </p>
      )}
    </>
  );
}

/** One option as a ticket: what it is, then the stub with its price and what to do with it. */
export function Ticket(props: { option: Fields; trip: Fields; lowest?: boolean; children: ReactNode }) {
  const { option: o, trip, lowest, children } = props;
  const price = o.price ?? o.price_per_night;
  return (
    <div className="drop-shadow-[0_2px_5px_rgb(14_29_69/0.1)]">
      <article
        aria-label={nameOf(o)}
        className="flex flex-col rounded-sheet bg-white sm:ticket sm:grid sm:grid-cols-[minmax(0,1fr)_15rem]"
      >
        <div className="flex flex-col justify-center gap-2.5 p-5">
          <Body option={o} trip={trip} />
        </div>
        <div className="flex items-center justify-between gap-4 border-t-2 border-dotted border-rule p-5 max-sm:pt-4 sm:my-4 sm:flex-col sm:items-stretch sm:justify-center sm:border-t-0 sm:border-l-2 sm:py-1">
          <div>
            {price && <p className="text-2xl leading-tight font-bold tracking-tight">{price}</p>}
            {o.price_per_night && <p className="text-sm text-muted">per night</p>}
            {lowest && <p className="text-sm font-semibold text-sky">Lowest of these</p>}
            {o.price_range && <p className="font-semibold first-letter:uppercase">{o.price_range}</p>}
          </div>
          {children}
        </div>
      </article>
    </div>
  );
}

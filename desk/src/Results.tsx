import { Fragment } from "react";
import { type Fields, type Link, isSafe } from "./api";
import { inOrder, key, label, nameOf, shown } from "./ui";

export function Details({ values }: { values: Fields }) {
  return (
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] items-baseline gap-x-6 gap-y-2">
      {inOrder(Object.keys(values)).map((k) => (
        <Fragment key={k}>
          <dt className="text-small">{label(k)}</dt>
          <dd className="font-semibold break-words">{shown(k, values[k]!)}</dd>
        </Fragment>
      ))}
    </dl>
  );
}

/** A link to the site that books. It opens a new tab and tells that page nothing about this one. */
export function OpenLink(props: { link: Link; name?: string; solid?: boolean; quiet?: boolean }) {
  const { link, name, solid = false, quiet = false } = props;
  if (!isSafe(link.url)) return null;
  const text = `${quiet ? "See more" : "Open"} on ${link.site}`;
  return (
    <a
      href={link.url}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={`${text}${name ? `: ${name}` : ""}, opens in a new tab`}
      className={quiet ? "inline-flex min-h-12 items-center self-start underline underline-offset-4" : key(solid)}
    >
      {text}
    </a>
  );
}

/** The number in "1,120 USD" or "$189", to compare the prices of one search. */
const amount = (o: Fields) => Number((o.price ?? o.price_per_night ?? "").replace(/[^\d.]/g, "")) || Infinity;

/** The row selected first: the lowest price, the first of a tie, or the first row when none has a price. */
export function cheapest(options: Fields[]): number {
  const prices = options.map(amount);
  return prices.indexOf(Math.min(...prices));
}

const stops = (n: string) => (n === "0" ? "Nonstop" : `${n} ${n === "1" ? "stop" : "stops"}`);

/** The small line under a name. The API gives no stops for the way back. */
function about(o: Fields): string {
  if (o.outbound_departure_time) {
    const out = o.number_stops && stops(o.number_stops);
    return (o.inbound_departure_time ? [out && `Out: ${out}`, "Return stops: see site"] : [out])
      .filter(Boolean)
      .join(", ");
  }
  const rated = [o.rating && `Rated ${o.rating}`, o.star_rating && `${o.star_rating} stars`];
  return [...rated, o.cuisine, o.street_address].filter(Boolean).join(", ");
}

/** The options of one search, one radio row each: the arrow keys move the choice. */
export function Results(props: { options: Fields[]; picked: number; onPick: (n: number) => void }) {
  const { options, picked, onPick } = props;
  return (
    <fieldset className="min-w-0 border-y border-dark">
      <legend className="sr-only">Options</legend>
      {options.map((o, n) => {
        const times = [o.outbound_departure_time, o.inbound_departure_time].filter(Boolean);
        const price = o.price ?? o.price_per_night;
        const small = about(o);
        return (
          <label
            key={n}
            className="flex min-h-14 flex-wrap items-center gap-x-4 gap-y-1 border-b border-dark py-2 last:border-b-0"
          >
            <input
              type="radio"
              name="options"
              checked={n === picked}
              onChange={() => onPick(n)}
              className="peer size-4 shrink-0 appearance-none rounded-full border border-dark bg-light checked:bg-dark checked:shadow-[inset_0_0_0_3px_var(--color-light)]"
            />
            {times.length > 0 && (
              <span className="flex shrink-0 flex-col text-data tabular-nums peer-checked:font-semibold">
                {times.map((t, i) => (
                  <span key={i}>{t}</span>
                ))}
              </span>
            )}
            {/* Under 6rem of room, the price moves to its own line and the name keeps the width. */}
            <span className="min-w-0 grow basis-24 break-words">
              {nameOf(o)}
              {small && <span className="block text-small">{small}</span>}
            </span>
            {(price ?? o.price_range) && (
              <span className="ml-auto shrink-0 text-right peer-checked:font-semibold">
                {price ? (
                  <span className="block text-data tabular-nums">{price}</span>
                ) : (
                  <span className="block first-letter:uppercase">{o.price_range}</span>
                )}
                {o.price_per_night && <span className="block text-small font-normal">per night</span>}
              </span>
            )}
          </label>
        );
      })}
    </fieldset>
  );
}

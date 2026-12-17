import type { CSSProperties } from "react";
import { type Check, type Fields, type Link, isSafe } from "./api";
import { Dot, key, nameOf } from "./ui";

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
      className={
        quiet ? "inline-flex min-h-12 items-center self-start underline underline-offset-4" : `${key(solid)} w-full`
      }
    >
      {text}
    </a>
  );
}

/** The first number in "1,120 USD for 1 adult" or "$189", to compare the prices of one search. */
const amount = (o: Fields) =>
  Number((o.price ?? o.price_per_night ?? "").match(/\d[\d,.]*/)?.[0].replaceAll(",", "")) || Infinity;

/** The row selected first: the lowest price, the first of a tie, or the first row when none has a price. */
export function cheapest(options: Fields[]): number {
  const prices = options.map(amount);
  return prices.indexOf(Math.min(...prices));
}

export const stops = (n: string) => (n === "0" ? "Nonstop" : `${n} ${n === "1" ? "stop" : "stops"}`);

const list = (...parts: (string | undefined)[]) => parts.filter(Boolean).join(", ");

/** The small lines under a name. The airports are those of the way out: the way back can use others. */
export function about(o: Fields): string[] {
  if (o.departure_date && o.outbound_departure_time) {
    const { departure_date, ...rest } = o; // a flight on another day than the user asked for
    return [[departure_date, o.return_date].filter(Boolean).join(" to "), ...about(rest)];
  }
  if (o.outbound_departure_time) {
    const airports = o.origin_airport && `${o.origin_airport} to ${o.destination_airport}`;
    const out = list(airports, o.number_stops && stops(o.number_stops));
    if (o.return_flight) return [`Out: ${out}`, `Return: ${o.return_flight}`];
    if (!o.inbound_departure_time) return [out];
    return [out && `Out: ${out}`, o.return_stops ? `Return: ${stops(o.return_stops)}` : "Return stops: see site"];
  }
  return [o.rating ? `Rated ${o.rating}` : ""];
}

const RESULTS = { "not met": "Not met", "not checked": "Not checked", met: "Met" }; // what to read first

/** Each wish of the user, and whether the options below meet it. The word says it, not only the dot. */
export function Checks({ checks }: { checks: Check[] }) {
  const order = Object.keys(RESULTS);
  return (
    <ul aria-label="Your wishes" className="space-y-1 text-small">
      {checks
        .toSorted((a, b) => order.indexOf(a.result) - order.indexOf(b.result))
        .map((c) => (
          <li key={c.wish} className="flex items-baseline gap-2">
            <Dot filled={c.result === "met"} />
            <span className="min-w-0 grow break-words first-letter:uppercase">{c.wish}</span>
            <span className="shrink-0 font-semibold">{RESULTS[c.result]}</span>
          </li>
        ))}
    </ul>
  );
}

/** The options of one search, one radio row each: the arrow keys move the choice. */
export function Results(props: { options: Fields[]; picked: number; onPick: (n: number) => void }) {
  const { options, picked, onPick } = props;
  return (
    <fieldset className="-mx-3 min-w-0 space-y-1">
      <legend className="sr-only">Options</legend>
      {options.map((o, n) => {
        const times = [o.outbound_departure_time, o.inbound_departure_time].filter(Boolean);
        const [price, note] = (o.price ?? o.price_per_night)?.split(/ (?=in total$|for 1 adult$|before taxes$)/) ?? [];
        const per = [o.price_per_night && "per night", note].filter(Boolean).join(" ");
        return (
          <label
            key={n}
            style={{ "--delay": `${n * 60}ms` } as CSSProperties}
            className="flex min-h-16 animate-wipe flex-wrap items-center gap-x-4 gap-y-1 rounded-xl px-3 py-2.5 hover:shadow-[inset_0_0_0_2px_var(--color-white)] has-checked:bg-white has-checked:text-blue has-focus-visible:outline-3 has-focus-visible:outline-offset-2 has-focus-visible:outline-white"
          >
            <input
              type="radio"
              name="options"
              checked={n === picked}
              onChange={() => onPick(n)}
              className="peer size-4 shrink-0 appearance-none rounded-full border-2 border-current outline-none checked:border-5"
            />
            {times.length > 0 && (
              <span className="flex shrink-0 flex-col text-data font-semibold">
                {times.map((t, i) => (
                  <span key={i}>{t}</span>
                ))}
              </span>
            )}
            {/* Under 6rem of room, the price moves to its own line and the name keeps the width. */}
            <span className="min-w-0 grow basis-24 break-words">
              <span className="font-semibold">{nameOf(o)}</span>
              {about(o)
                .filter(Boolean)
                .map((line) => (
                  <span key={line} className="block text-small">
                    {line}
                  </span>
                ))}
            </span>
            {price && (
              <span className="ml-auto shrink-0 text-right font-semibold">
                <span className="block text-data">{price}</span>
                {per && <span className="block text-small font-normal">{per}</span>}
              </span>
            )}
          </label>
        );
      })}
    </fieldset>
  );
}

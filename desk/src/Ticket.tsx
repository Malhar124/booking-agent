import { Fragment, type ReactNode } from "react";
import { type Fields, type Link, isSafe } from "./api";

const NAME_KEYS = ["restaurant_name", "hotel_name", "airlines"];
const HIDDEN = new Set([...NAME_KEYS, "link", "site"]);
const LABELS: Record<string, string> = {
  outbound_departure_time: "Departs",
  inbound_departure_time: "Returns",
  number_stops: "Stops",
  price_per_night: "Per night",
  rating: "Guest rating",
  price_range: "Price range",
  street_address: "Address",
  star_rating: "Stars",
};

export const nameOf = (o: Fields) => o[NAME_KEYS.find((k) => k in o) ?? ""] ?? "this option";
const label = (k: string) => LABELS[k] ?? k.charAt(0).toUpperCase() + k.slice(1).replaceAll("_", " ");
const WORDS: Record<string, string> = { True: "Yes", False: "No" };
const shown = (k: string, v: string) => (k === "number_stops" && v === "0" ? "Nonstop" : (WORDS[v] ?? v));

export function Details({ values }: { values: Fields }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm tabular-nums">
      {Object.entries(values).map(([k, v]) => (
        <Fragment key={k}>
          <dt className="text-muted">{label(k)}</dt>
          <dd className="font-semibold break-words">{shown(k, v)}</dd>
        </Fragment>
      ))}
    </dl>
  );
}

/** A link to the site that books. It opens a new tab and tells that page nothing about this one. */
export function OpenLink({ link, name }: { link: Link; name?: string }) {
  if (!isSafe(link.url)) return null;
  return (
    <a
      href={link.url}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={`Open on ${link.site}${name ? `: ${name}` : ""}, opens in a new tab`}
      className="inline-flex min-h-11 w-full items-center justify-center rounded-sm bg-sign px-4 py-2 text-center font-bold text-ink hover:bg-sign-dark sm:w-auto"
    >
      Open on {link.site}
    </a>
  );
}

/** One option as a ticket: the details, then the stub that holds what to do with it. */
export function Ticket({ option, children }: { option: Fields; children: ReactNode }) {
  const details = Object.fromEntries(Object.entries(option).filter(([k]) => !HIDDEN.has(k)));
  return (
    <article
      aria-label={nameOf(option)}
      className="grid grid-cols-1 rounded-md border border-rule bg-ticket sm:grid-cols-[minmax(0,1fr)_12rem]"
    >
      <div className="space-y-3 p-4">
        <h3 className="text-xl leading-tight font-extrabold">{nameOf(option)}</h3>
        <Details values={details} />
      </div>
      <div className="flex items-center border-t-2 border-dashed border-rule p-4 sm:border-t-0 sm:border-l-2">
        {children}
      </div>
    </article>
  );
}

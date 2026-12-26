import { type Offer, type Plan, type Trip, isSafe } from "./api";
import { Checks, OpenLink, about } from "./Results";
import { sayDate } from "./Trip";
import { rupees } from "./TripPanel";
import { ON_WHITE, nameOf } from "./ui";

const SOURCES: Record<string, string> = {
  Aviasales: "Flight prices that Aviasales users found in the last 48 hours.",
  "Google Flights": "Flight prices from Google Flights.",
};

function after(day: string, nights: number): string {
  const [y, m, d] = day.split("-").map(Number) as [number, number, number];
  return new Date(y, m - 1, d + nights).toLocaleDateString("en-CA"); // YYYY-MM-DD
}

/** One part of the trip: what, when, for how much, and the key to the site that sells it. */
export function Part({ offer, people }: { offer: Offer; people: number }) {
  const { option: o, kind, day, nights } = offer;
  const { departure_date: _, return_date: __, ...rest } = o; // the line with the days says them
  const times = [o.outbound_departure_time, o.inbound_departure_time].filter(Boolean).join(" / ");
  const stay = `${nights} ${nights === 1 ? "night" : "nights"}`;
  const when = [sayDate(day), nights > 0 && sayDate(after(day, nights))].filter(Boolean).join(" to ");
  const per =
    kind === "hotel"
      ? `a night${o.price_per_night?.endsWith("before taxes") ? ", before taxes" : ""}`
      : [people > 1 && `for ${people} travellers`, nights > 0 && "both ways"].filter(Boolean).join(", ");
  return (
    <section aria-label={kind === "hotel" ? "Hotel" : "Flight"} className="space-y-3 p-4">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
        <div className="min-w-0 grow basis-40 break-words">
          <h3 className="font-semibold">{nameOf(o)}</h3>
          <p className="text-small">{kind === "hotel" ? `${when}, ${stay}` : when}</p>
          {times && <p className="text-small">Leaves at {times}</p>}
          {about(rest)
            .filter(Boolean)
            .map((line) => (
              <p key={line} className="text-small">
                {line}
              </p>
            ))}
          {o.tickets && <p className="text-small first-letter:uppercase">{o.tickets}</p>}
        </div>
        {offer.price !== null && (
          <p className="ml-auto shrink-0 text-right">
            <span className="block text-data font-semibold">{rupees(offer.price)}</span>
            {per && <span className="block text-small">{per}</span>}
          </p>
        )}
      </div>
      {o.link && isSafe(o.link) && (
        <a
          href={o.link}
          target="_blank"
          rel="noopener noreferrer"
          aria-label={`Open on ${o.site}: ${nameOf(o)}, opens in a new tab`}
          className={`${ON_WHITE} w-full`}
        >
          Open on {o.site}
        </a>
      )}
    </section>
  );
}

/** The plan as one ticket: the parts, then the total. Below it, what code checked and what it could not. */
export function PlanView({ plan, trip }: { plan: Plan; trip: Trip }) {
  const people = Number(trip.people?.value ?? 1);
  const parts = [plan.flight, plan.hotel].filter((o): o is Offer => o !== null);
  const source = plan.flight && SOURCES[plan.flight.option.site ?? ""];
  const unsure = plan.checks.some((c) => c.result === "not checked");
  const fits = unsure ? "This plan meets every limit that I could check." : "This plan meets all your limits.";
  const taxed = plan.tax != null;
  const net = !taxed && plan.hotel?.option.price_per_night?.endsWith("before taxes");
  return (
    <div className="space-y-4">
      <p className="animate-wipe text-pretty">
        {plan.lead || (parts.length ? fits : "I found nothing for this trip.")}
      </p>
      {parts.length > 0 && (
        <div className="animate-wipe divide-y-2 divide-dashed divide-blue rounded-2xl bg-white text-blue">
          {parts.map((o) => (
            <Part key={o.kind} offer={o} people={people} />
          ))}
          {plan.total !== null && (
            <p className="flex items-baseline justify-between gap-4 p-4 font-semibold">
              <span>
                Total
                {taxed && (
                  <span className="block text-small font-normal">with about {rupees(plan.tax!)} hotel tax</span>
                )}
                {net && <span className="block text-small font-normal">before the taxes of the hotel</span>}
              </span>
              <span className="text-title">{rupees(plan.total)}</span>
            </p>
          )}
        </div>
      )}
      {plan.notes.map((n) => (
        <p key={n} className="text-pretty">
          {n}
        </p>
      ))}
      {plan.links.map((l) => (
        <OpenLink key={l.url} link={l} solid={parts.length === 0} />
      ))}
      {plan.tips?.map((t) => (
        <p key={t} className="text-pretty">
          {t}
        </p>
      ))}
      {plan.checks.length > 0 && <Checks checks={plan.checks} />}
      {parts.length > 0 && (
        <p className="text-small">
          {[source, plan.hotel && "Hotel prices from Google Hotels.", "The site shows the price now."]
            .filter(Boolean)
            .join(" ")}
        </p>
      )}
    </div>
  );
}

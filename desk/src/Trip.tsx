import { type FormEvent, useState } from "react";
import type { Domain, Fields } from "./api";
import { PRIMARY, SECONDARY, inOrder, label, shown } from "./ui";

// What each step cannot run without, in the order the agent asks (SGD's required slots, and NEEDS
// in agent/travel.py). The panel shows the gaps and the quick answers fill them.
const NEEDED: Record<string, string[]> = {
  SearchOnewayFlight: ["origin_city", "destination_city", "departure_date"],
  SearchRoundtripFlights: ["origin_city", "destination_city", "departure_date", "return_date"],
  SearchHotel: ["destination", "check_in_date", "number_of_days"],
  FindRestaurants: ["cuisine", "city"],
  ReserveRestaurant: ["restaurant_name", "city", "time"],
};
export const gaps = (intent: string | undefined, known: Fields) =>
  (NEEDED[intent ?? ""] ?? []).filter((k) => !(k in known));

function title(domain: Domain | null, f: Fields): string {
  if (domain === "flight") {
    if (f.origin_city && f.destination_city) return `${f.origin_city} to ${f.destination_city}`;
    return f.destination_city ? `To ${f.destination_city}` : "Your flight";
  }
  if (domain === "hotel") return f.destination ? `Stay in ${f.destination}` : "Your stay";
  if (domain === "restaurant") return f.restaurant_name ?? (f.city ? `A table in ${f.city}` : "Your table");
  return "Your request";
}

// Choosing a restaurant also copies its own facts into the state: those are on its ticket.
const OWN_FACTS = ["phone_number", "street_address", "has_live_music", "serves_alcohol", "price_range"];

/** What the agent has understood so far. It fills in as the words are read, before the reply. */
export function Trip({ domain, known, intent }: { domain: Domain | null; known: Fields; intent?: string }) {
  const given = Object.keys(known).filter((k) => !(known.restaurant_name && OWN_FACTS.includes(k)));
  const rows = inOrder([...(NEEDED[intent ?? ""] ?? []), ...given]);
  return (
    <section aria-labelledby="trip-heading" className="overflow-hidden bg-white lg:rounded-sheet lg:shadow-sheet">
      <div className="relative flex items-start px-4 py-3 lg:h-52 lg:p-5">
        <div className="sky absolute inset-0 bg-[position:30%_0%] [view-transition-name:sky] lg:bg-[position:50%_100%]" />
        <h2
          id="trip-heading"
          className="relative text-lg leading-tight font-bold tracking-tight text-balance text-white lg:text-[1.75rem]"
        >
          {title(domain, known)}
        </h2>
      </div>
      {rows.length === 0 ? (
        <p className="px-4 py-3 text-sm text-muted lg:p-5 lg:text-base">
          The details you give show here. You can change any of them in a message.
        </p>
      ) : (
        <dl className="flex gap-5 overflow-x-auto px-4 py-2.5 lg:block lg:px-5 lg:py-2">
          {rows.map((k) => {
            const v = known[k];
            return (
              <div
                key={k}
                className="shrink-0 lg:flex lg:items-baseline lg:justify-between lg:gap-4 lg:border-b lg:border-rule lg:py-2.5 lg:last:border-0"
              >
                <dt className="text-xs text-muted lg:text-base">{label(k)}</dt>
                {v === undefined ? (
                  <dd className="text-sm text-muted italic lg:text-base">Not given yet</dd>
                ) : (
                  <dd
                    key={v}
                    className="animate-fill rounded-sm text-sm font-semibold break-words lg:px-1.5 lg:text-right lg:text-base"
                  >
                    {shown(k, v)}
                  </dd>
                )}
              </div>
            );
          })}
        </dl>
      )}
    </section>
  );
}

const ASKS: Record<string, string> = {
  origin_city: "Which city do you leave from?",
  destination_city: "Where do you want to fly?",
  departure_date: "What day do you leave?",
  return_date: "What day do you come back?",
  destination: "Which city do you want to stay in?",
  check_in_date: "What day do you check in?",
  number_of_days: "How many nights?",
  cuisine: "What kind of food?",
  city: "In which city?",
  restaurant_name: "Which restaurant?",
  time: "What time should the table be for?",
};
/** The agent asks with SGD's slot descriptions ("the number of days in the reservation"). */
export const ask = (slot: string, said: string) => ASKS[slot] ?? said;

// What the button says and what the agent reads. The slot is "number of days" in SGD, so nights go as days.
const CHOICES: Record<string, [string, string][]> = {
  cuisine: ["Italian", "Japanese", "Mexican", "Indian", "Seafood"].map((c) => [c, c]),
  time: ["6 pm", "7 pm", "8 pm", "9 pm"].map((t) => [t, t]),
  number_of_days: [1, 2, 3, 4, 5, 7].map((n) => [`${n} ${n === 1 ? "night" : "nights"}`, `${n} days`]),
};

/** "2027-03-10" as the agent reads dates: "March 10th". */
export function sayDate(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number) as [number, number, number];
  const month = new Date(y, m - 1, d).toLocaleDateString("en-US", { month: "long" });
  const end = d > 10 && d < 14 ? "th" : (["th", "st", "nd", "rd"][d % 10] ?? "th");
  return `${month} ${d}${end}`;
}
const isoDay = (ahead: number) => {
  const d = new Date();
  d.setDate(d.getDate() + ahead);
  return d.toLocaleDateString("en-CA"); // YYYY-MM-DD in local time
};

/** Answers to the agent's question that are faster to press than to type. */
export function QuickAnswers({ slot, onSay }: { slot: string; onSay: (shown: string, sent: string) => void }) {
  const [day, setDay] = useState("");
  if (slot.endsWith("_date")) {
    const submit = (e: FormEvent) => {
      e.preventDefault();
      onSay(sayDate(day), sayDate(day));
    };
    return (
      <form onSubmit={submit} className="flex flex-wrap gap-2">
        {/* Under a year ahead: the agent reads a date with no year as the next one. */}
        <input
          type="date"
          required
          aria-label={label(slot)}
          value={day}
          min={isoDay(0)}
          max={isoDay(364)}
          onChange={(e) => setDay(e.target.value)}
          className="min-h-11 rounded-control border border-rule bg-white px-3 font-semibold"
        />
        <button type="submit" className={PRIMARY} disabled={!day}>
          Use this date
        </button>
      </form>
    );
  }
  const choices = CHOICES[slot];
  return choices ? (
    <div role="group" aria-label="Quick answers" className="flex flex-wrap gap-2">
      {choices.map(([text, sent]) => (
        <button key={text} type="button" className={SECONDARY} onClick={() => onSay(text, sent)}>
          {text}
        </button>
      ))}
    </div>
  ) : null;
}

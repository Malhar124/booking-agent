import { type FormEvent, useState } from "react";
import type { Domain, Fields } from "./api";
import { Dot, OUTLINE, inOrder, label, shown } from "./ui";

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
/** The request in one line, for a phone: "New York to Chicago, March 5th". */
export const oneLine = (domain: Domain | null, f: Fields) =>
  [title(domain, f), f.departure_date ?? f.check_in_date ?? f.time].filter(Boolean).join(", ");

// Choosing a restaurant also copies its own facts into the state: those are on its row.
const OWN_FACTS = ["phone_number", "street_address", "has_live_music", "serves_alcohol", "price_range"];

/** What the agent has understood so far. Each dot fills as a detail is read, before the reply. */
export function Trip({ domain, known, intent }: { domain: Domain | null; known: Fields; intent?: string }) {
  const [open, setOpen] = useState(false); // on a phone: the details under the one line
  const given = Object.keys(known).filter((k) => !(known.restaurant_name && OWN_FACTS.includes(k)));
  const rows = inOrder([...(NEEDED[intent ?? ""] ?? []), ...given]);
  return (
    <section aria-labelledby="trip-heading" className="px-4 py-2 lg:p-6">
      <h2 id="trip-heading" className="font-semibold max-lg:sr-only">
        Request
      </h2>
      <button
        type="button"
        aria-expanded={open}
        aria-controls="trip-details"
        onClick={() => setOpen(!open)}
        className="flex min-h-12 w-full items-center justify-between gap-4 text-left lg:hidden"
      >
        <span className="min-w-0 truncate font-semibold">{oneLine(domain, known)}</span>
        <span className="shrink-0 text-small underline underline-offset-4">
          {open ? "Hide details" : "All details"}
        </span>
      </button>
      <div id="trip-details" className={open ? "" : "max-lg:hidden"}>
        {rows.length === 0 ? (
          <p className="mt-2">The details you give show here. You can change any of them in a message.</p>
        ) : (
          <dl className="mt-2 space-y-2">
            {rows.map((k) => (
              <div key={k}>
                <dt className="flex items-center gap-2 text-small">
                  <Dot filled={k in known} />
                  {label(k)}
                </dt>
                <dd className="pl-4 break-words">{k in known ? shown(k, known[k]!) : "Not given yet"}</dd>
              </div>
            ))}
          </dl>
        )}
      </div>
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
  number_of_days: [["1 night", "1 day"], ...[2, 3, 4, 5, 7].map((n): [string, string] => [`${n} nights`, `${n} days`])],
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
          className="min-h-12 rounded-lg border border-dark bg-light px-4"
        />
        <button type="submit" className={OUTLINE} disabled={!day}>
          Use this date
        </button>
      </form>
    );
  }
  const choices = CHOICES[slot];
  return choices ? (
    <div role="group" aria-label="Quick answers" className="flex flex-wrap gap-2">
      {choices.map(([text, sent]) => (
        <button key={text} type="button" className={OUTLINE} onClick={() => onSay(text, sent)}>
          {text}
        </button>
      ))}
    </div>
  ) : null;
}

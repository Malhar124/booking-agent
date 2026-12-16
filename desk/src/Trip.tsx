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

// The start of a message that changes one detail. The user types the rest. Each one is checked with
// the local model: it ignored "Leave on ", "At " and, at times, "Go to ".
const CHANGE: Record<string, string> = {
  origin_city: "Leave from ",
  destination_city: "Fly to ",
  departure_date: "Departure date: ",
  return_date: "Return on ",
  destination: "Stay in ",
  check_in_date: "Check in on ",
  number_of_days: "Number of days: ",
  cuisine: "Food: ",
  city: "In ",
  date: "On ",
  time: "Time: ",
  party_size: "Guests: ",
  max_price: "At most $",
  wish: "I also want ",
};

// Choosing a restaurant also copies its own facts into the state: those are on its row.
const OWN_FACTS = ["phone_number", "street_address", "has_live_music", "serves_alcohol", "price_range"];

/** What the agent has understood so far. Each detail shows as it is read, before the reply; press one to change it. */
export function Trip(props: {
  domain: Domain | null;
  known: Fields;
  intent?: string;
  onChange: (start: string) => void;
}) {
  const { domain, known, intent, onChange } = props;
  const given = Object.keys(known).filter((k) => !(known.restaurant_name && OWN_FACTS.includes(k)));
  const rows = inOrder([...(NEEDED[intent ?? ""] ?? []), ...given]);
  const name = title(domain, known);
  const long = name.split(" ").some((w) => w.length > 14); // "Thiruvananthapuram" must not break
  return (
    <section aria-label="Request">
      <h2
        key={name}
        className={`animate-wipe font-bold tracking-tight text-balance break-words ${long ? "text-heading" : "text-title"}`}
      >
        {name}
      </h2>
      {rows.length > 0 && (
        <ul
          aria-label="Details"
          className="-mx-5 mt-3 flex gap-x-5 gap-y-2 overflow-x-auto px-5 [scrollbar-width:none] lg:flex-wrap lg:overflow-visible"
        >
          {rows.map((k) => (
            <li key={k} className="shrink-0">
              <button
                type="button"
                aria-label={`Change ${label(k)}: ${k in known ? shown(k, known[k]!) : "Not given yet"}`}
                className="group min-h-12 text-left"
                onClick={() => onChange(CHANGE[k] ?? `${label(k)}: `)}
              >
                <span className="flex items-center gap-1.5 text-small">
                  <Dot key={String(k in known)} filled={k in known} />
                  {label(k)}
                </span>
                <span className="block font-semibold underline decoration-2 underline-offset-4 group-hover:decoration-4">
                  {k in known ? shown(k, known[k]!) : "Not given yet"}
                </span>
              </button>
            </li>
          ))}
        </ul>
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
          className="min-h-12 rounded-xl border-2 border-white bg-blue px-4 scheme-dark"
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

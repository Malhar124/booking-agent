// What several parts of the page share: button styles, slot names in words, and the small icons.
import type { Domain, Fields } from "./api";

const BUTTON =
  "inline-flex min-h-11 items-center justify-center rounded-control px-4 py-2 text-center font-semibold transition-[background-color,scale] active:scale-[0.97] disabled:cursor-not-allowed disabled:opacity-45";
export const PRIMARY = `${BUTTON} bg-ink text-white enabled:hover:bg-sky`;
export const SECONDARY = `${BUTTON} bg-mist text-ink enabled:hover:bg-[#cbdafa]`;
export const HANDOFF = `${BUTTON} bg-sign text-ink hover:bg-sign-dark`; // only for links that leave for a booking site

// Also the order in which the page lists them.
const LABELS: Record<string, string> = {
  origin_city: "From",
  destination_city: "To",
  departure_date: "Leaving",
  return_date: "Returning",
  outbound_departure_time: "Departs",
  inbound_departure_time: "Returns",
  number_stops: "Stops",
  passengers: "Travellers",
  seating_class: "Cabin",
  airlines: "Airline",
  destination: "City",
  hotel_name: "Hotel",
  check_in_date: "Check-in",
  number_of_days: "Nights",
  number_of_rooms: "Rooms",
  price_per_night: "Per night",
  rating: "Guest rating",
  star_rating: "Stars",
  has_wifi: "Wi-Fi",
  restaurant_name: "Restaurant",
  cuisine: "Cuisine",
  city: "City",
  date: "Date",
  time: "Time",
  party_size: "Guests",
  price_range: "Price range",
  street_address: "Address",
};
const ORDER = Object.keys(LABELS);
const place = (k: string) => (ORDER.includes(k) ? ORDER.indexOf(k) : ORDER.length);
export const inOrder = (keys: string[]) => [...new Set(keys)].sort((a, b) => place(a) - place(b));

const WORDS: Record<string, string> = { True: "Yes", False: "No", dontcare: "Any" };

export const label = (k: string) => LABELS[k] ?? k.charAt(0).toUpperCase() + k.slice(1).replaceAll("_", " ");
export const shown = (k: string, v: string) => (k === "number_stops" && v === "0" ? "Nonstop" : (WORDS[v] ?? v));

const NAME_KEYS = ["restaurant_name", "hotel_name", "airlines"];
export const nameOf = (o: Fields) => o[NAME_KEYS.find((k) => k in o) ?? ""] ?? "this option";

const PATHS: Record<Domain, string> = {
  flight: "M21 15.5v-2l-8-5V3.6a1.5 1.5 0 0 0-3 0v4.9l-8 5v2l8-2.5v5l-2 1.5V21l3.5-1 3.5 1v-1.5l-2-1.5v-5z",
  hotel: "M3 5v14h2v-3h14v3h2v-7a4 4 0 0 0-4-4h-6v6H5V5zm5 3.5a2.25 2.25 0 1 0 0 4.5 2.25 2.25 0 0 0 0-4.5z",
  restaurant: "M7 3v7H6V3H4v7a3 3 0 0 0 2.5 3v8h2v-8A3 3 0 0 0 11 10V3H9v7H8V3zm10 0c-2 0-3.5 2.5-3.5 6v5H16v7h2V3z",
};

export function Icon({ of, className = "" }: { of: Domain; className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" className={`size-5 shrink-0 ${className}`}>
      <path d={PATHS[of]} />
    </svg>
  );
}

/** The mark: a cabin window. Its sky moves while the agent works. */
export function Window({ moving = false, className = "" }: { moving?: boolean; className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={`sky inline-block h-7 w-5.5 shrink-0 rounded-[0.7rem] bg-[length:500%] bg-[position:40%_78%] ring-2 ring-white ${moving ? "animate-drift" : ""} ${className}`}
    />
  );
}

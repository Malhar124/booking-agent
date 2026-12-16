// What several parts of the page share: the keys, the dot, and slot names in words.
import type { Fields } from "./api";

// A key is solid for the next action, outlined for any other, dashed when it is not available.
// Hover adds a second pixel of line; a press swaps the two tones. Only the press fades: a fade when a
// key changes from solid to outline would flash a third tone.
const KEY =
  "inline-flex min-h-12 items-center justify-center rounded-full border border-dark px-6 text-center font-semibold select-none active:transition-colors active:duration-120 disabled:cursor-not-allowed disabled:border-dashed disabled:bg-light disabled:text-dark disabled:shadow-none";
export const SOLID = `${KEY} bg-dark text-light hover:shadow-[inset_0_0_0_2px_var(--color-light)] active:bg-light active:text-dark`;
export const OUTLINE = `${KEY} bg-light text-dark hover:shadow-[inset_0_0_0_1px_var(--color-dark)] active:bg-dark active:text-light`;
export const key = (solid: boolean) => (solid ? SOLID : OUTLINE);

/** Which key is solid: the first rule that applies. At most one at a time. */
export function solidKey(now: {
  busy: boolean;
  typed: boolean;
  pending: boolean;
  open: boolean;
  asked: boolean;
}): "send" | "confirm" | "result" | null {
  if (now.busy) return null;
  if (now.typed) return "send";
  if (now.pending) return "confirm";
  if (now.open) return "result"; // "Open on ..." or "Choose"
  return now.asked ? null : "send"; // the answers to a question are equal
}

/** Filled: known. Hollow: still missing. Red: an error. */
export function Dot({ filled = false, error = false }: { filled?: boolean; error?: boolean }) {
  const tone = error ? "border-error bg-error" : filled ? "border-dark bg-dark" : "border-dark";
  return <span aria-hidden="true" className={`inline-block size-2 shrink-0 rounded-full border ${tone}`} />;
}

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

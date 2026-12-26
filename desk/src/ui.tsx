// What several parts of the page share: the keys, the dot, and slot names in words.
import type { Fields } from "./api";

// A key is solid for the next action, outlined for any other, dashed when it is not available.
// Hover adds more line; a press swaps the two tones and sinks the key. The tones never fade: a fade
// makes a third tone.
const KEY =
  "inline-flex min-h-12 items-center justify-center rounded-xl border-2 px-5 text-center font-semibold select-none transition-transform duration-120 ease-out-strong active:scale-[0.97] disabled:cursor-not-allowed disabled:border-dashed disabled:bg-blue disabled:text-white disabled:shadow-none";
export const SOLID = `${KEY} border-white bg-white text-blue hover:shadow-[inset_0_0_0_2px_var(--color-blue)] active:bg-blue active:text-white`;
export const OUTLINE = `${KEY} border-white bg-blue text-white hover:shadow-[inset_0_0_0_1px_var(--color-white)] active:bg-white active:text-blue`;
/** The next action inside a white block. */
export const ON_WHITE = `${KEY} border-blue bg-blue text-white hover:shadow-[inset_0_0_0_2px_var(--color-white)] focus-visible:outline-blue active:bg-white active:text-blue`;
export const TEXT_KEY =
  "min-h-12 font-semibold underline decoration-2 underline-offset-4 hover:decoration-4 disabled:cursor-not-allowed disabled:decoration-2 disabled:decoration-dashed";
/** A row over the full width of the panel, in a list with a rule between the rows. */
export const ROWS = "-mx-5 divide-y-2 divide-white border-y-2 border-white lg:-mx-6";
export const ROW =
  "min-h-14 w-full px-5 py-3 text-left hover:shadow-[inset_0_0_0_2px_var(--color-white)] focus-visible:-outline-offset-4 active:bg-white active:text-blue lg:px-6";
/** The key of a part that opens. index.css draws its plus and minus. */
export const SUMMARY = "mb-1 flex min-h-13 items-center justify-between gap-4 border-t-2 border-white font-semibold";
export const key = (solid: boolean) => (solid ? SOLID : OUTLINE);

/** The panel over the map, and its height on a phone before there is a conversation. */
export const PANEL =
  "fixed inset-x-0 bottom-0 flex flex-col rounded-t-3xl border-t-2 border-white bg-blue pb-[env(safe-area-inset-bottom)] lg:inset-y-7 lg:right-auto lg:left-7 lg:h-auto lg:w-115 lg:rounded-3xl lg:border-2 lg:pb-0";
export const HALF = "h-[66dvh] [@media(max-height:30rem)]:max-lg:h-dvh";

/** Which key is solid: the first rule that applies. At most one at a time. */
export function solidKey(now: {
  busy: boolean;
  typed: boolean;
  open: boolean;
  asked: boolean;
}): "send" | "result" | null {
  if (now.busy) return null;
  if (now.typed) return "send";
  if (now.open) return "result"; // "Open on ..."
  return now.asked ? null : "send"; // the answers to a question are equal
}

/** Filled: known. Hollow: still missing. Red: an error. */
export function Dot({ filled = false, error = false }: { filled?: boolean; error?: boolean }) {
  const tone = error ? "border-error bg-error" : filled ? "border-white bg-white" : "border-white";
  return (
    <span
      aria-hidden="true"
      className={`inline-block size-2.5 shrink-0 rounded-full border-2 ${tone} ${filled ? "animate-pop" : ""}`}
    />
  );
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
  max_price: "Price limit",
  wish: "Also",
};
const ORDER = Object.keys(LABELS);
const place = (k: string) => (ORDER.includes(k) ? ORDER.indexOf(k) : ORDER.length);
export const inOrder = (keys: string[]) => [...new Set(keys)].sort((a, b) => place(a) - place(b));

const WORDS: Record<string, string> = { True: "Yes", False: "No", dontcare: "Any" };

export const label = (k: string) => LABELS[k] ?? k.charAt(0).toUpperCase() + k.slice(1).replaceAll("_", " ");
/** `sign` is the sign of the app's currency: the agent sends a limit as a number. */
export const shown = (k: string, v: string, sign: string) => {
  if (k === "max_price") return sign + Number(v).toLocaleString(sign === "₹" ? "en-IN" : "en-US");
  return k === "number_stops" && v === "0" ? "Nonstop" : (WORDS[v] ?? v);
};

const NAME_KEYS = ["hotel_name", "airlines"];
export const nameOf = (o: Fields) => o[NAME_KEYS.find((k) => k in o) ?? ""] ?? "this option";

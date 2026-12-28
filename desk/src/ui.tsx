// What several parts of the page share: the panel, all that you press, the white block, and slot names
// in words. The rules are in ADR-024. Use these before you write a class for a key, a field or a row.
import type { ReactNode, RefObject } from "react";
import type { Fields } from "./api";

// What you can press has a line: a box around it, or a line under its words. Hover doubles the line, a
// press swaps the two tones, and dashed means not available. The tones never fade: a fade makes a third
// tone. A key is solid for the next action, and outlined for any other.
const KEY =
  "inline-flex min-h-key items-center justify-center rounded-key border-2 px-part py-near text-center font-semibold select-none transition-transform duration-120 ease-out-strong active:scale-[0.97] disabled:cursor-not-allowed disabled:border-dashed disabled:bg-blue disabled:text-white disabled:shadow-none";
export const SOLID = `${KEY} border-white bg-white text-blue hover:shadow-[inset_0_0_0_2px_var(--color-blue)] active:bg-blue active:text-white`;
export const OUTLINE = `${KEY} border-white bg-blue text-white hover:shadow-[inset_0_0_0_2px_var(--color-white)] active:bg-white active:text-blue`;
/** The next action inside a white block. */
export const ON_WHITE = `${KEY} border-blue bg-blue text-white hover:shadow-[inset_0_0_0_2px_var(--color-white)] focus-visible:outline-blue active:bg-white active:text-blue`;
/** A link in a sentence. */
export const LINK = "underline decoration-2 underline-offset-4 hover:decoration-4";
export const TEXT_KEY = `inline-flex min-h-key items-center font-semibold ${LINK} disabled:cursor-not-allowed disabled:decoration-2 disabled:decoration-dashed`;
/** A line of a list that you can press. The chosen one is white. */
export const ROW =
  "min-h-key rounded-key border-2 border-white px-part py-near text-left hover:shadow-[inset_0_0_0_2px_var(--color-white)] active:bg-white active:text-blue";
/** What you fill in. */
export const FIELD = "min-h-key rounded-key border-2 border-white bg-blue px-part scheme-dark";
/** What the agent brings: an offer, or an error. */
export const BLOCK = "rounded-block bg-white text-blue";
export const key = (solid: boolean) => (solid ? SOLID : OUTLINE);

// The two heights of the panel on a phone: a first screen, and a page to read.
const HALF = "h-[66dvh] [@media(max-height:30rem)]:max-lg:h-dvh";
const TALL = "h-[75dvh] [@media(max-height:40rem)]:max-lg:h-dvh";

/** The panel over the map: the name and the keys, then what stays in view, then what scrolls, then the
 *  message box. A line marks each edge where text goes out of view. */
export function Panel(props: {
  at?: RefObject<HTMLDivElement | null>;
  tall?: boolean;
  keys?: ReactNode;
  top?: ReactNode;
  foot?: ReactNode;
  children: ReactNode;
}) {
  const { at, tall = true, keys, top, foot, children } = props;
  return (
    <div
      ref={at}
      className={`fixed inset-x-0 bottom-0 flex flex-col rounded-t-panel border-t-2 border-white bg-blue pb-[env(safe-area-inset-bottom)] lg:inset-y-apart lg:right-auto lg:left-apart lg:h-auto lg:w-115 lg:rounded-panel lg:border-2 lg:pb-0 ${tall ? TALL : HALF}`}
    >
      <header className="flex shrink-0 items-center justify-between gap-part px-edge py-line">
        <h1 className="flex min-h-key items-center font-bold">BookingDesk</h1>
        {keys && <div className="flex gap-part">{keys}</div>}
      </header>
      {top && <div className="shrink-0 px-edge pb-part">{top}</div>}
      <main className="flex min-h-0 grow flex-col">
        <div className="min-h-0 grow overflow-y-auto overscroll-contain border-t-2 border-white px-edge">
          {/* The space is inside: a sticky key then stands on the edge, with no row showing under it. */}
          <div className="pt-part pb-edge">{children}</div>
        </div>
        {foot}
      </main>
    </div>
  );
}

/** An error, the same everywhere: the red dot and what went wrong, then what to do. */
export function Alert({ id, title, children }: { id?: string; title: string; children?: ReactNode }) {
  return (
    <div id={id} role="alert" className={`${BLOCK} animate-wipe space-y-line p-part break-words`}>
      <p className="flex items-baseline gap-near font-semibold text-error">
        <Dot error />
        <span className="min-w-0 text-pretty">{title}</span>
      </p>
      {children && <p className="text-pretty">{children}</p>}
    </div>
  );
}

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
/** The agent sends a limit as a number, in rupees. */
export const shown = (k: string, v: string) => {
  if (k === "max_price") return "₹" + Number(v).toLocaleString("en-IN");
  return k === "number_stops" && v === "0" ? "Nonstop" : (WORDS[v] ?? v);
};

const NAME_KEYS = ["hotel_name", "airlines"];
export const nameOf = (o: Fields) => o[NAME_KEYS.find((k) => k in o) ?? ""] ?? "this option";

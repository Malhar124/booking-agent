// What several parts of the page share: the panel, all that you press, the white block, and slot names
// in words. The rules are in ADR-024. Use these before you write a class for a key, a field or a row.
import { type ReactNode, type RefObject, useRef, useState } from "react";
import { Grip, keptSize } from "./Grip";
import type { Fields } from "./api";

// What you can press has a line: a box around it, or a line under its words. Hover doubles the line, a
// press swaps the two tones, and dashed means not available. The tones never fade: a fade makes a third
// tone. A key is solid for the next action, and outlined for any other.
const KEY =
  "inline-flex min-h-key items-center justify-center gap-near rounded-key border-2 px-part py-near text-center font-semibold select-none transition-transform duration-120 ease-out-strong active:scale-[0.97] disabled:cursor-not-allowed disabled:border-dashed disabled:bg-blue disabled:text-white disabled:shadow-none";
export const SOLID = `${KEY} border-white bg-white text-blue hover:shadow-[inset_0_0_0_2px_var(--color-blue)] active:bg-blue active:text-white`;
export const OUTLINE = `${KEY} border-white bg-blue text-white hover:shadow-[inset_0_0_0_2px_var(--color-white)] active:bg-white active:text-blue`;
/** The next action inside a white block. */
export const ON_WHITE = `${KEY} border-blue bg-blue text-white hover:shadow-[inset_0_0_0_2px_var(--color-white)] focus-visible:outline-blue active:bg-white active:text-blue`;
/** A link in a sentence. */
export const LINK = "underline decoration-2 underline-offset-4 hover:decoration-4";
export const TEXT_KEY = `inline-flex min-h-key items-center gap-near font-semibold ${LINK} disabled:cursor-not-allowed disabled:decoration-2 disabled:decoration-dashed`;
/** A line of a list that you can press. The chosen one is white. */
export const ROW =
  "min-h-key rounded-key border-2 border-white px-part py-near text-left hover:shadow-[inset_0_0_0_2px_var(--color-white)] active:bg-white active:text-blue";
/** What you fill in. */
export const FIELD = "min-h-key rounded-key border-2 border-white bg-blue px-part scheme-dark";
/** What the agent brings: an offer, or an error. */
export const BLOCK = "rounded-block bg-white text-blue";
export const key = (solid: boolean) => (solid ? SOLID : OUTLINE);

// The size of the panel until the user changes it with the grip (ADR-030). On a phone a first screen
// is lower than a page to read, which leaves the strip that the map needs.
const HALF = "h-(--bookingdesk-height,75dvh) [@media(max-height:30rem)]:max-lg:h-(--bookingdesk-height,100dvh)";
const TALL = "h-(--bookingdesk-height,88dvh) [@media(max-height:40rem)]:max-lg:h-(--bookingdesk-height,100dvh)";
const LIMITS = "max-lg:max-h-dvh max-lg:min-h-[min(24rem,100dvh)] lg:max-w-[60vw] lg:min-w-96";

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
  const own = useRef<HTMLDivElement>(null);
  const panel = at ?? own;
  const [size] = useState(keptSize); // then the grip changes the style itself
  return (
    <div
      ref={panel}
      style={size}
      className={`fixed inset-x-0 bottom-0 flex flex-col rounded-t-panel border-t-2 border-white bg-blue pb-[env(safe-area-inset-bottom)] lg:inset-y-apart lg:right-auto lg:left-apart lg:h-auto lg:w-(--bookingdesk-width,28.75rem) lg:rounded-panel lg:border-2 lg:pb-0 ${LIMITS} ${tall ? TALL : HALF}`}
    >
      <header className="flex shrink-0 items-center justify-between gap-part px-edge pt-part pb-line lg:pt-line">
        <h1 className="flex min-h-key items-center font-bold">BookingDesk</h1>
        {/* Over the grip, which has the rest of this line on a phone. */}
        {keys && <div className="relative z-1 flex flex-wrap justify-end gap-x-part">{keys}</div>}
      </header>
      {/* In a low panel this part scrolls, and the conversation and the message box stay. */}
      {top && <div className="min-h-0 overflow-y-auto px-edge pb-part">{top}</div>}
      <main className="flex min-h-fit shrink-0 grow basis-0 flex-col">
        <div className="min-h-20 grow overflow-y-auto overscroll-contain border-t-2 border-white px-edge contain-size">
          {/* The space is inside: a sticky key then stands on the edge, with no row showing under it. */}
          <div className="pt-part pb-edge">{children}</div>
        </div>
        {foot}
      </main>
      <Grip panel={panel} />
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

// Every icon of the page (ADR-025): 16 px, in a line of 2 px like all others. An icon always stands
// next to its word, so a screen reader hears the word only.
const ICONS = {
  fold: "M3 6l5 5 5-5",
  tab: "M5 11l6-6M6 5h5v5",
  met: "M3 8.5l3.5 3.5L13 5",
  "not met": "M4 4l8 8M12 4l-8 8",
  "not checked": "M5.5 6a2.5 2.5 0 1 1 3.6 2.2c-.7.4-1.1.8-1.1 1.6M8 12.9v.1",
  From: "M2.5 3v10M6 8h7.5M10 4.5L13.5 8 10 11.5",
  To: "M8 14.5c3-2.9 4.5-5.4 4.5-7.7a4.5 4.5 0 0 0-9 0c0 2.3 1.5 4.8 4.5 7.7zM8 6.8v.1",
  Nights: "M13.5 9.6A6 6 0 1 1 6.4 2.5a4.8 4.8 0 0 0 7.1 7.1z",
};

/** As high as one line of the text next to it, so it stands on the first line of a long text. */
export function Icon({ name, className = "" }: { name: keyof typeof ICONS; className?: string }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`h-lh w-4 shrink-0 ${className}`}
    >
      <path d={ICONS[name]} />
    </svg>
  );
}

/** A title that opens and closes what is under it. */
export function Fold(props: { title: string; open?: boolean; small?: boolean; children: ReactNode }) {
  const { title, open, small, children } = props;
  return (
    <details open={open} className={small ? "text-small" : undefined}>
      <summary className={TEXT_KEY}>
        {title}
        <Icon name="fold" className="in-open:rotate-180" />
      </summary>
      {children}
    </details>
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

/** The sign of one detail of the trip: hollow while it is missing, then its icon, or a full dot. */
export function Mark({ name, known }: { name: string; known: boolean }) {
  const icon = name === "City" ? "To" : name; // the city of a stay
  if (known && (icon === "From" || icon === "To" || icon === "Nights")) {
    return <Icon name={icon} className="animate-pop" />;
  }
  return <Dot key={String(known)} filled={known} />;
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

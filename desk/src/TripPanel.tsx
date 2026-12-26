import { type FormEvent, type ReactNode, useRef, useState } from "react";
import { ApiError, type Trip, type Value } from "./api";
import { OFFLINE } from "./Start";
import { isoDay, sayDate } from "./Trip";
import { Dot, OUTLINE, SOLID, TEXT_KEY } from "./ui";

/** One control of an editor: an input of this type, or a list of choices. */
interface Control {
  field: string;
  label: string;
  type: "text" | "number" | "date" | "time" | "choice";
  value: string;
  min?: number;
  max?: number;
  step?: number;
  choices?: [value: string, text: string][];
  read?: (typed: string) => Value | string[]; // what the agent gets
}
interface Detail {
  name: string;
  text: string;
  known: boolean;
  controls: Control[];
  clear?: { text: string; fields: string[] }; // the key that removes it
}
export type Change = [field: string, value: Value | string[] | null];

export const rupees = (n: number) => `₹${Math.round(n).toLocaleString("en-IN")}`;
const STOPS = ["Nonstop", "At most 1 stop", "At most 2 stops"];
const list = (typed: string) =>
  typed
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);

/** "January 14th", "January 14th to January 18th", or "Any day in January". */
export function days(from: string, to: string): string {
  if (from === to) return sayDate(from);
  const [y, m] = from.split("-").map(Number) as [number, number];
  const last = new Date(y, m, 0).getDate();
  if (from.endsWith("-01") && to === `${from.slice(0, 8)}${last}`) {
    return `Any day in ${new Date(y, m - 1, 1).toLocaleDateString("en-US", { month: "long" })}`;
  }
  return `${sayDate(from)} to ${sayDate(to)}`;
}

/** The trip in the order in which a person says it. A limit shows only when the user gave one. */
export function detailsOf(trip: Trip): Detail[] {
  const must = trip.must ?? {};
  const value = (f: { value: Value } | null | undefined) => (f ? String(f.value) : "");
  const flies = Boolean(trip.flight) || !trip.hotel;
  const number = (field: string, label: string, at: string, rest: Partial<Control> = {}): Control => ({
    field,
    label,
    type: "number",
    value: at,
    read: Number,
    ...rest,
  });
  const city = (name: string, field: "origin" | "destination"): Detail => ({
    name,
    text: value(trip[field]) || "Not given yet",
    known: Boolean(trip[field]),
    controls: [{ field, label: "City", type: "text", value: value(trip[field]) }],
  });
  const limit = (field: string, name: string, say: (v: string) => string, control: Partial<Control>): Detail[] =>
    must[field]
      ? [
          {
            name,
            text: say(value(must[field])),
            known: true,
            controls:
              control.type === undefined
                ? []
                : [{ field, label: name, type: "text", value: value(must[field]), ...control }],
            clear: { text: "Remove", fields: [field] },
          },
        ]
      : [];
  const money: Partial<Control> = { type: "number", min: 200, read: Number };
  const choose = (choices: [string, string][], read?: Control["read"]): Partial<Control> => ({
    type: "choice",
    choices,
    read,
  });
  const from = value(trip.date_from);
  const nights = value(trip.nights);
  const people = value(trip.people) || "1";
  const wants = trip.hotel ? (trip.flight ? "both" : "hotel") : "flight";
  const not = value(trip.avoid?.airlines);
  const also = (trip.prefer ?? []).map((f) => String(f.value)).join(", ");

  return [
    ...(flies ? [city("From", "origin")] : []),
    city(flies ? "To" : "City", "destination"),
    {
      name: flies ? "Leaving" : "Check-in",
      text: from ? days(from, value(trip.date_to) || from) : "Not given yet",
      known: Boolean(from),
      controls: [
        { field: "date_from", label: "First day", type: "date", value: from },
        { field: "date_to", label: "Last day", type: "date", value: value(trip.date_to) },
      ],
    },
    {
      name: "Nights",
      text: nights || (trip.hotel ? "Not given yet" : "One way"),
      known: Boolean(nights) || !trip.hotel,
      controls: [number("nights", "Nights", nights, { min: 1, max: 30 })],
      clear: nights && !trip.hotel ? { text: "One way", fields: ["nights"] } : undefined,
    },
    {
      name: "Travellers",
      text: people,
      known: true,
      controls: [number("people", "Travellers", people, { min: 1, max: 9 })],
    },
    {
      name: "Looking for",
      text: { both: "Flight and hotel", flight: "Flight", hotel: "Hotel" }[wants],
      known: true,
      controls: [
        {
          field: "wants",
          label: "Looking for",
          ...choose([
            ["both", "Flight and hotel"],
            ["flight", "Flight"],
            ["hotel", "Hotel"],
          ]),
          type: "choice",
          value: wants,
        },
      ],
    },
    {
      name: "Budget in total",
      text: trip.budget_inr ? rupees(Number(trip.budget_inr.value)) : "No limit",
      known: Boolean(trip.budget_inr),
      controls: [number("budget_inr", "Rupees, for all travellers", value(trip.budget_inr), { min: 500, step: 1 })],
      clear: trip.budget_inr ? { text: "No limit", fields: ["budget_inr"] } : undefined,
    },
    ...limit("max_stops", "Stops", (v) => STOPS[Number(v)] ?? `At most ${v} stops`, {
      ...choose(
        STOPS.map((s, i): [string, string] => [String(i), s]),
        Number,
      ),
    }),
    ...limit("max_fare", "Flight price", (v) => `At most ${rupees(Number(v))}`, money),
    ...limit("leave_after", "Leave after", (v) => v, { type: "time" }),
    ...limit("leave_before", "Leave before", (v) => v, { type: "time" }),
    ...limit("cabin", "Cabin", (v) => v, {
      ...choose(["Economy", "Premium Economy", "Business", "First Class"].map((c): [string, string] => [c, c])),
    }),
    ...limit("max_night", "Hotel price", (v) => `At most ${rupees(Number(v))} a night`, money),
    ...limit("stars", "Stars", (v) => `${v} or more`, { type: "number", min: 1, max: 5, read: Number }),
    ...limit("min_rating", "Guest rating", (v) => `${v} or more`, {
      type: "number",
      min: 1,
      max: 5,
      step: 0.1,
      read: Number,
    }),
    ...limit("wifi", "Wi-Fi", () => "Yes", {}),
    ...(not
      ? [
          {
            name: "Airline",
            text: `Not ${not}`,
            known: true,
            controls: [
              { field: "airlines", label: "Airlines to avoid", type: "text" as const, value: not, read: list },
            ],
            clear: { text: "Remove", fields: ["airlines"] },
          },
        ]
      : []),
    ...(also
      ? [
          {
            name: "Also",
            text: also,
            known: true,
            controls: [
              { field: "prefer", label: "Wishes, with commas", type: "text" as const, value: also, read: list },
            ],
            clear: { text: "Remove", fields: ["prefer"] },
          },
        ]
      : []),
  ];
}

/** What the trip needs to change to look for another part. */
const WANTS: Record<string, Change[]> = {
  both: [
    ["flight", true],
    ["hotel", true],
  ],
  flight: [
    ["flight", true],
    ["hotel", null],
  ],
  hotel: [
    ["hotel", true],
    ["flight", null],
  ],
};

const INPUT = "min-h-12 w-full rounded-xl border-2 border-white bg-blue px-3 scheme-dark";

function Editor(props: { detail: Detail; onSave: (changes: Change[]) => Promise<void>; onClose: () => void }) {
  const { detail, onSave, onClose } = props;
  const [typed, setTyped] = useState(() => detail.controls.map((c) => c.value));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(changes: Change[]) {
    if (changes.length === 0) return onClose();
    setSaving(true);
    setError(null);
    try {
      await onSave(changes);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : OFFLINE);
      setSaving(false); // the editor stays open with what the user typed
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    const changes = detail.controls.flatMap((c, i): Change[] => {
      const now = typed[i]!.trim();
      if (now === c.value || !now) return [];
      return c.field === "wants" ? WANTS[now]! : [[c.field, c.read ? c.read(now) : now]];
    });
    void save(changes);
  }

  return (
    <form
      onSubmit={submit}
      onKeyDown={(e) => e.key === "Escape" && onClose()}
      aria-label={`Change ${detail.name}`}
      className="mt-3 animate-wipe space-y-3"
    >
      <div className="flex gap-3">
        {detail.controls.map((c, i) => {
          const set = (text: string) => setTyped((t) => t.map((old, at) => (at === i ? text : old)));
          return (
            <label key={c.field} className="block min-w-0 grow basis-0 text-small font-semibold">
              <span className="block pb-1">{c.label}</span>
              {c.type === "choice" ? (
                <select
                  autoFocus={i === 0}
                  value={typed[i]}
                  onChange={(e) => set(e.target.value)}
                  className={`${INPUT} text-body`}
                >
                  {c.choices!.map(([value, text]) => (
                    <option key={value} value={value}>
                      {text}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  autoFocus={i === 0}
                  type={c.type}
                  value={typed[i]}
                  required
                  min={c.type === "date" ? isoDay(0) : c.min}
                  max={c.type === "date" ? isoDay(330) : c.max}
                  step={c.step}
                  maxLength={c.type === "text" ? 200 : undefined}
                  autoComplete="off"
                  onChange={(e) => set(e.target.value)}
                  className={`${INPUT} text-body`}
                />
              )}
            </label>
          );
        })}
      </div>
      {error && (
        <p role="alert" className="rounded-xl bg-white p-3 font-semibold text-error">
          {error}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        {detail.controls.length > 0 && (
          <button type="submit" className={SOLID} disabled={saving}>
            Save and search
          </button>
        )}
        {detail.clear && (
          <button
            type="button"
            className={OUTLINE}
            disabled={saving}
            onClick={() => void save(detail.clear!.fields.map((f): Change => [f, null]))}
          >
            {detail.clear.text}
          </button>
        )}
        <button type="button" className={TEXT_KEY} onClick={onClose}>
          Cancel
        </button>
      </div>
    </form>
  );
}

export function title(trip: Trip): string {
  const [from, to] = [trip.origin?.value, trip.destination?.value];
  if (trip.hotel && !trip.flight) return to ? `Stay in ${to}` : "Your stay";
  return from && to ? `${from} to ${to}` : to ? `To ${to}` : "Your trip";
}

/** What the agent understood. Press a detail to change it: no message and no model is needed. */
export function TripPanel({ trip, onSave }: { trip: Trip; onSave: (changes: Change[]) => Promise<void> }): ReactNode {
  const [open, setOpen] = useState<string | null>(null);
  const keys = useRef<Record<string, HTMLButtonElement | null>>({});
  const details = detailsOf(trip);
  const editing = details.find((d) => d.name === open);
  const name = title(trip);
  const long = name.split(" ").some((w) => w.length > 14); // "Thiruvananthapuram" must not break
  const close = () => {
    keys.current[open ?? ""]?.focus();
    setOpen(null);
  };
  return (
    <section aria-label="Trip">
      <h2
        key={name}
        className={`animate-wipe font-bold tracking-tight text-balance break-words ${long ? "text-heading" : "text-title"}`}
      >
        {name}
      </h2>
      <ul
        aria-label="Details"
        className="-mx-5 -mb-1 mt-2 flex gap-x-5 gap-y-2 overflow-x-auto px-5 py-1 [scrollbar-width:none] lg:flex-wrap lg:overflow-visible"
      >
        {details.map((d) => (
          <li key={d.name} className="shrink-0">
            <button
              ref={(el) => {
                keys.current[d.name] = el;
              }}
              type="button"
              aria-expanded={d.name === open}
              aria-label={`Change ${d.name}: ${d.text}`}
              className="group min-h-12 max-w-64 text-left"
              onClick={() => setOpen(d.name === open ? null : d.name)}
            >
              <span className="flex items-center gap-1.5 text-small">
                <Dot key={String(d.known)} filled={d.known} />
                {d.name}
              </span>
              <span className="block truncate font-semibold underline decoration-2 underline-offset-4 group-hover:decoration-4">
                {d.text}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {editing && (
        <Editor
          key={editing.name}
          detail={editing}
          onClose={close}
          onSave={async (changes) => {
            await onSave(changes);
            close();
          }}
        />
      )}
    </section>
  );
}

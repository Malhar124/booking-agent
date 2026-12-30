// The flights that the user booked, on any site (agent/bookings.py, ADR-035).
import { type ChangeEvent, type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { ApiError, type Booking, type BookingRow, type PriceNow, bookingApi } from "./api";
import { PageTitle } from "./Info";
import { pdfText } from "./pdf";
import { Part } from "./PlanView";
import { Key } from "./Sources";
import { OFFLINE } from "./Start";
import { sayDate } from "./Trip";
import { rupees } from "./TripPanel";
import { Alert, BLOCK, FIELD, Fold, OUTLINE, SOLID, TEXT_KEY } from "./ui";

const why = (e: unknown) => (e instanceof ApiError ? e.message : OFFLINE);

/** One call at a time, and the reason when it failed. */
function useCall() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function call(work: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (e) {
      setError(why(e));
    }
    setBusy(false);
  }
  return { busy, error, call };
}

/** One saved flight: what it is, what the rule of the 48 hours says, and its price now. */
function Saved({ row, onGone }: { row: BookingRow; onGone: () => void }) {
  const { id, booking: b, guard } = row;
  const [found, setFound] = useState<{ live: boolean; price: PriceNow }>();
  const { busy, error, call } = useCall();
  const route = `${b.origin} to ${b.destination}`;
  const check = (live: boolean) => void call(async () => setFound({ live, price: await bookingApi.price(id, live) }));

  function remove() {
    if (!window.confirm("Delete this booking here? Your ticket at the airline stays as it is.")) return;
    void call(async () => {
      await bookingApi.remove(id);
      onGone();
    });
  }

  return (
    <li aria-label={route} className="space-y-near">
      <div className={`${BLOCK} space-y-near p-part`}>
        <div className="flex flex-wrap items-start justify-between gap-x-part gap-y-line">
          <div className="min-w-0 grow basis-40 break-words">
            <h4 className="font-semibold">{route}</h4>
            <p className="text-small">
              {sayDate(b.day)} at {b.time}
              {b.back && `, back on ${sayDate(b.back)}`}
            </p>
            <p className="text-small">{[b.airline, b.flight].filter(Boolean).join(" ")}</p>
          </div>
          <p className="ml-auto shrink-0 text-right">
            <span className="block text-data font-semibold">{rupees(b.price)}</span>
            <span className="block text-small">paid{b.people > 1 && ` for ${b.people} travellers`}</span>
          </p>
        </div>
        <p className="text-pretty">{guard.text}</p>
      </div>
      <div role="status" className="space-y-near empty:hidden">
        {busy && <p>One moment</p>}
        {!busy && found && <p className="text-pretty">{found.price.text}</p>}
      </div>
      {!busy && found?.price.offer && (
        <>
          <div className={BLOCK}>
            <Part offer={found.price.offer} people={b.people} />
          </div>
          <h5 className="font-semibold">Before you change</h5>
          <ol className="list-decimal space-y-near pl-apart">
            {found.price.steps.map((step) => (
              <li key={step} className="text-pretty">
                {step}
              </li>
            ))}
          </ol>
        </>
      )}
      {error && <Alert title={error} />}
      {!busy && guard.state !== "left" && !found && (
        <button type="button" className={`${OUTLINE} w-full`} onClick={() => check(false)}>
          Compare with the price now
        </button>
      )}
      {!busy && found && !found.live && (
        <Key text="Check live price" cost="This uses 1 paid search." onClick={() => check(true)} />
      )}
      <div className="flex flex-wrap gap-x-part">
        {guard.state !== "left" && (
          <a href={bookingApi.calendar(id)} download className={TEXT_KEY}>
            Add to calendar
          </a>
        )}
        <button type="button" className={TEXT_KEY} disabled={busy} aria-label={`Delete ${route}`} onClick={remove}>
          Delete
        </button>
      </div>
    </li>
  );
}

interface Control {
  name: keyof Booking;
  label: string;
  type?: "date" | "time" | "number";
  max?: number;
  optional?: boolean;
  pattern?: string;
}
const CONTROLS: Control[] = [
  { name: "origin", label: "From" },
  { name: "destination", label: "To" },
  { name: "day", label: "Day of the flight", type: "date" },
  { name: "time", label: "Leaves at", type: "time" },
  { name: "back", label: "Flight back, if any", type: "date", optional: true },
  { name: "airline", label: "Airline" },
  { name: "flight", label: "Flight number, if known", optional: true, pattern: "[A-Za-z0-9]{2}[ \\-]?[0-9]{1,4}" },
  { name: "people", label: "Travellers", type: "number", max: 9 },
  { name: "price", label: "Paid for all, in ₹", type: "number", max: 10_000_000 },
  { name: "booked_on", label: "Booked on", type: "date" },
  { name: "booked_at", label: "Booked at, if known", type: "time", optional: true },
];

function Labelled({ label, wide, children }: { label: string; wide?: boolean; children: ReactNode }) {
  return (
    <label className={`block min-w-0 grow text-small font-semibold ${wide ? "basis-full" : "basis-36"}`}>
      <span className="block pb-near">{label}</span>
      {children}
    </label>
  );
}

/** What the form has, as the server wants it. */
function booking(form: HTMLFormElement): Booking {
  const typed = Object.fromEntries([...new FormData(form)].map(([k, v]) => [k, String(v).trim() || null]));
  return {
    ...(typed as unknown as Booking),
    flight: typed.flight?.toUpperCase().replace("-", " ") ?? null,
    price: Number(typed.price),
    people: Number(typed.people),
    direct: typed.direct === "airline",
  };
}

/** First the ticket, as a PDF or as text, then its fields, which the user checks. */
function Add({ onSaved }: { onSaved: () => Promise<void> }) {
  const [text, setText] = useState("");
  const [read, setRead] = useState<Awaited<ReturnType<typeof bookingApi.read>>>(); // undefined: the ticket is not read yet
  const { busy, error, call } = useCall();
  const title = useRef<HTMLHeadingElement>(null);
  const file = useRef<HTMLInputElement>(null);
  const started = useRef(false);
  useEffect(() => {
    if (started.current) title.current?.focus(); // the key with the focus is gone
    started.current = true;
  }, [read]);

  function open(e: ChangeEvent<HTMLInputElement>) {
    const chosen = e.target.files?.[0];
    e.target.value = ""; // so that the same file can be chosen again
    if (chosen) void call(async () => setRead(await bookingApi.read(await pdfText(chosen))));
  }

  function look(e: FormEvent) {
    e.preventDefault();
    void call(async () => setRead(await bookingApi.read(text)));
  }

  function save(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    void call(async () => {
      await bookingApi.save(booking(form));
      await onSaved();
    });
  }

  if (!read) {
    return (
      <section aria-label="Add a booking" className="space-y-part">
        <h3 ref={title} tabIndex={-1} className="font-semibold outline-none">
          Add a booking
        </h3>
        <p className="text-pretty">
          Choose the PDF of your ticket. The airline or the travel site sent it with the email of your booking.
        </p>
        <input ref={file} type="file" accept="application/pdf,.pdf" aria-label="PDF ticket" hidden onChange={open} />
        <button type="button" className={SOLID} disabled={busy} onClick={() => file.current?.click()}>
          Choose the PDF ticket
        </button>
        <div role="status" className="empty:hidden">
          {busy && <p>Reading your ticket</p>}
        </div>
        {error && <Alert title={error} />}
        <p className="text-small text-pretty">
          The file stays on your device. Only its text goes to the server, where rules read it. The text is not kept,
          and no AI model gets it. Names and the booking code are not kept.
        </p>
        <Fold title="No PDF? Paste the text">
          <form aria-label="Paste the text" onSubmit={look} className="space-y-part">
            <p className="text-pretty">
              Open the email of your booking, or the booking on the site. Select all of it, copy it, and paste it here.
            </p>
            <Labelled label="Text of your ticket">
              <textarea
                value={text}
                required
                rows={5}
                maxLength={20_000}
                onChange={(e) => setText(e.target.value)}
                className={`${FIELD} block w-full py-near text-body`}
              />
            </Labelled>
            <button type="submit" className={OUTLINE} disabled={busy}>
              Read the text
            </button>
          </form>
        </Fold>
        <button type="button" className={TEXT_KEY} disabled={busy} onClick={() => setRead({})}>
          Fill it in myself
        </button>
      </section>
    );
  }
  const asked = Object.keys(read).length > 0; // the server names each field, also one that it could not read
  const some = Object.values(read).some((v) => v !== null);
  return (
    <form aria-label="Check your ticket" onSubmit={save} className="space-y-part">
      <div>
        <h3 ref={title} tabIndex={-1} className="font-semibold outline-none">
          Check your ticket
        </h3>
        {asked && (
          <p className="text-pretty">
            {read.left
              ? "This flight has already left, so I cannot help with it. Start again with a ticket for a later flight."
              : some
                ? "This is what I could read. Compare each field with your ticket: a wrong one gives wrong advice."
                : "I could read nothing in this ticket. Fill it in yourself."}
          </p>
        )}
      </div>
      <div className="flex flex-wrap items-end gap-x-near gap-y-part">
        {CONTROLS.map(({ name, label, optional, type = "text", ...limits }) => (
          <Labelled key={name} label={label}>
            <input
              name={name}
              type={type}
              required={!optional}
              defaultValue={String(read[name] ?? "")}
              min={type === "number" ? 1 : undefined}
              maxLength={type === "text" ? 40 : undefined}
              autoComplete="off"
              className={`${FIELD} w-full text-body`}
              {...limits}
            />
          </Labelled>
        ))}
        <Labelled label="Bought from" wide>
          <select
            name="direct"
            required
            defaultValue={read.direct === false ? "other" : ""}
            className={`${FIELD} w-full text-body`}
          >
            <option value="">Choose</option>
            <option value="airline">The airline, on its own site or app</option>
            <option value="other">A travel site or an agent</option>
          </select>
        </Labelled>
      </div>
      {error && <Alert title={error} />}
      <div className="flex flex-wrap items-center gap-x-part gap-y-near">
        <button type="submit" className={SOLID} disabled={busy}>
          Save booking
        </button>
        <button type="button" className={TEXT_KEY} disabled={busy} onClick={() => setRead(undefined)}>
          Start again
        </button>
      </div>
    </form>
  );
}

/** `shared`: there is no login, so all visitors have the same list. */
export function Bookings({ shared }: { shared: boolean }) {
  const [rows, setRows] = useState<BookingRow[] | null>(); // undefined: asking. null: no answer
  const [adding, setAdding] = useState(false);
  const top = useRef<HTMLHeadingElement>(null);

  async function load() {
    setRows((await bookingApi.list()).bookings);
  }
  useEffect(() => {
    load().catch(() => setRows(null));
  }, []);

  async function changed() {
    await load();
    setAdding(false);
    top.current?.focus();
  }

  return (
    <div className="space-y-apart">
      <PageTitle>Bookings</PageTitle>
      <p className="text-pretty">
        Save a flight that you booked on any site. I say until when you can cancel it for free, and compare the price
        now with the price that you paid. I do not watch it for you: come back to look.
      </p>
      {shared && (
        <p className="text-pretty">There is no login here. Everyone who can open this page sees the same bookings.</p>
      )}
      {rows === undefined && <p role="status">Loading your bookings</p>}
      {rows === null && <Alert title="Your bookings did not load. Reload the page." />}
      {rows && (
        <section className="space-y-part">
          <h3 ref={top} tabIndex={-1} className="font-semibold outline-none">
            {rows.length ? "Your flights" : "No bookings yet"}
          </h3>
          {rows.length > 0 && (
            <ul aria-label="Your flights" className="space-y-apart">
              {rows.map((row) => (
                <Saved key={row.id} row={row} onGone={() => void changed().catch(() => setRows(null))} />
              ))}
            </ul>
          )}
        </section>
      )}
      {rows && (adding || rows.length === 0) && <Add onSaved={changed} />}
      {rows && !adding && rows.length > 0 && (
        <button type="button" className={OUTLINE} onClick={() => setAdding(true)}>
          Add a booking
        </button>
      )}
    </div>
  );
}

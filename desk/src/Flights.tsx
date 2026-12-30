// The saved flights on the first screen. All that a user can do with them is on their page: Bookings.tsx.
import { type ReactNode, useEffect, useState } from "react";
import { type Booking, type BookingRow, bookingApi } from "./api";
import { isoDay, sayDate } from "./Trip";
import { Alert, ROW, TEXT_KEY } from "./ui";

export const when = (b: Booking) => `${sayDate(b.day)} at ${b.time}${b.back ? `, back on ${sayDate(b.back)}` : ""}`;

const NEXT = 3;

/** The next flights, then `children`. They show together: with the flights a moment later, the keys
 *  under them would move away while the user presses. */
export function Flights({ children }: { children: ReactNode }) {
  const [rows, setRows] = useState<BookingRow[] | null>(); // undefined: asking. null: no answer
  useEffect(() => {
    bookingApi
      .list()
      .then((r) => setRows(r.bookings))
      .catch(() => setRows(null));
  }, []);
  // The first flight can be over while the flight back is still to come.
  const next = rows?.filter(({ booking: b, guard }) => guard.state !== "left" || (b.back && b.back >= isoDay(0))) ?? [];
  return (
    <div hidden={rows === undefined} className="space-y-apart">
      {rows === null && <Alert title="Your bookings did not load. Reload the page." />}
      {next.length > 0 && (
        <section className="space-y-near">
          <h3 className="font-semibold">Your bookings</h3>
          <ul aria-label="Your bookings" className="space-y-near">
            {next.slice(0, NEXT).map(({ id, booking: b }) => (
              <li key={id}>
                <a href="#bookings" className={`${ROW} block break-words`}>
                  <span className="block font-semibold">
                    {b.origin} to {b.destination}
                  </span>
                  <span className="block text-small">{when(b)}</span>
                  <span className="block text-small">{[b.airline, b.flight].filter(Boolean).join(" ")}</span>
                </a>
              </li>
            ))}
          </ul>
          {next.length > NEXT && (
            <a href="#bookings" className={TEXT_KEY}>
              All bookings
            </a>
          )}
        </section>
      )}
      {children}
    </div>
  );
}

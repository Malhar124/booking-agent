import { useEffect, useState } from "react";
import { type TripRow, accountApi } from "./api";
import { days, title } from "./TripPanel";
import { TEXT_KEY } from "./ui";

/** On the first screen: the trips of before. With no login they are the trips of this computer. */
export function Trips({ days: kept, onOpen }: { days?: number; onOpen: (id: string) => void }) {
  const [trips, setTrips] = useState<TripRow[]>([]);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let here = true;
    accountApi
      .trips()
      .then((r) => here && setTrips(r.trips))
      .catch(() => here && setFailed(true));
    return () => {
      here = false;
    };
  }, []);

  if (failed) return <p role="alert">Your trips did not load. Reload the page.</p>;
  return (
    trips.length > 0 && (
      <section className="space-y-3">
        <h3 className="font-bold">Your trips</h3>
        <ul aria-label="Your trips" className="-mx-3 space-y-1">
          {trips.map(({ trip_id, trip }) => (
            <li key={trip_id}>
              <button
                type="button"
                className="min-h-13 w-full rounded-xl px-3 py-2 text-left hover:bg-white hover:text-blue active:bg-white active:text-blue"
                onClick={() => onOpen(trip_id)}
              >
                <span className="block font-semibold">{title(trip)}</span>
                {trip.date_from && (
                  <span className="block text-small">
                    {days(String(trip.date_from.value), String((trip.date_to ?? trip.date_from).value))}
                  </span>
                )}
              </button>
            </li>
          ))}
        </ul>
        {kept && <p className="text-small">A trip stays for {kept} days after its last message.</p>}
      </section>
    )
  );
}

/** On the first screen: who is logged in, and the way out. */
export function Account({ email, onOut }: { email: string; onOut: () => void }) {
  const [error, setError] = useState("");

  function leave(call: () => Promise<void>, failed: string) {
    call()
      .then(onOut)
      .catch(() => setError(failed));
  }

  function remove() {
    if (!window.confirm("Delete your account and all your trips? You cannot get them back.")) return;
    leave(accountApi.remove, "The account was not deleted. Try again.");
  }

  return (
    <section aria-label="Your account" className="space-y-3">
      <p className="text-small break-words">Logged in as {email}</p>
      <div className="flex gap-5">
        <button
          type="button"
          className={TEXT_KEY}
          onClick={() => leave(accountApi.logOut, "You are not logged out. Try again.")}
        >
          Log out
        </button>
        <button type="button" className={TEXT_KEY} onClick={remove}>
          Delete account
        </button>
      </div>
      {error && (
        <p role="alert" className="font-semibold">
          {error}
        </p>
      )}
    </section>
  );
}

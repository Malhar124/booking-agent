// The user, and the chats of before. With no login they are the chats of all who can open the page.
import { type ReactNode, useEffect, useRef, useState } from "react";
import { type TripRow, accountApi, agentApi } from "./api";
import { PageTitle } from "./Info";
import { isoDay, sayDate } from "./Trip";
import { days, title } from "./TripPanel";
import { Alert, OUTLINE, ROW, TEXT_KEY } from "./ui";

/** undefined: asking. null: no answer. `open`: the chat on the page. A new one is asked for again:
 *  the list can be faster than the agent, which saves the chat first. */
function useTrips(open?: string | null) {
  const [found, setFound] = useState<{ trips: TripRow[]; more: boolean } | null>();
  useEffect(() => {
    if (found && !open) return; // the chat was closed
    let here = true;
    accountApi
      .trips()
      .then((r) => here && setFound(r))
      .catch(() => here && setFound((old) => old ?? null));
    return () => {
      here = false;
    };
  }, [open]);
  return [found, setFound] as const;
}

/** One chat of before: its trip, and what `children` adds. */
function Chat({ row, onOpen, children }: { row: TripRow; onOpen: () => void; children?: ReactNode }) {
  const { date_from: from, date_to: to } = row.trip;
  return (
    <button type="button" className={`${ROW} w-full min-w-0 break-words`} onClick={onOpen}>
      <span className="block font-semibold">{title(row.trip)}</span>
      {from && <span className="block text-small">{days(String(from.value), String((to ?? from).value))}</span>}
      {children}
    </button>
  );
}

const NEWEST = 3;

/** On the first screen: the way back to the newest chats. */
export function Trips({ onOpen }: { onOpen: (id: string) => void }) {
  const [found] = useTrips();
  if (found === null) return <Alert title="Your trips did not load. Reload the page." />;
  if (!found?.trips.length) return null;
  return (
    <section className="space-y-near">
      <h3 className="font-semibold">Your trips</h3>
      <ul aria-label="Your trips" className="space-y-near">
        {found.trips.slice(0, NEWEST).map((row) => (
          <li key={row.trip_id}>
            <Chat row={row} onOpen={() => onOpen(row.trip_id)} />
          </li>
        ))}
      </ul>
      {found.trips.length > NEWEST && (
        <a href="#profile" className={TEXT_KEY}>
          Chat history
        </a>
      )}
    </section>
  );
}

/** "Today", or the date on which the chat was last used, where the user is. */
function dayOf(row: TripRow): string {
  const day = new Date(row.updated).toLocaleDateString("en-CA");
  return day === isoDay(0) ? "Today" : day === isoDay(-1) ? "Yesterday" : sayDate(day);
}

interface Chats {
  days?: number;
  open: string | null;
  onOpen: (id: string) => Promise<void>;
  onGone: (id: string) => void;
}

function History({ days: kept, open, onOpen, onGone }: Chats) {
  const [found, setFound] = useTrips(open);
  const [error, setError] = useState("");
  const top = useRef<HTMLHeadingElement>(null);

  function attempt(work: Promise<unknown>, failed: string) {
    setError("");
    work.catch(() => setError(`${failed} Try again.`));
  }

  async function more() {
    const next = await accountApi.trips(found!.trips.at(-1)!.updated);
    // A chat that was used after the first page came can be in both.
    setFound((now) => {
      const old = now?.trips ?? [];
      const ids = new Set(old.map((t) => t.trip_id));
      return { trips: [...old, ...next.trips.filter((t) => !ids.has(t.trip_id))], more: next.more };
    });
  }

  async function remove(id: string) {
    await agentApi.remove(id);
    setFound((now) => now && { ...now, trips: now.trips.filter((t) => t.trip_id !== id) });
    top.current?.focus(); // the key with the focus is gone
    onGone(id);
  }

  const byDay = new Map<string, TripRow[]>();
  for (const row of found?.trips ?? []) byDay.set(dayOf(row), [...(byDay.get(dayOf(row)) ?? []), row]);
  return (
    <section className="space-y-part">
      <div>
        <h3 ref={top} tabIndex={-1} className="font-semibold outline-none">
          Chat history
        </h3>
        {kept && <p className="text-small">A chat stays for up to {kept} days after its last message.</p>}
      </div>
      {error && <Alert title={error} />}
      {found === undefined && <p role="status">Loading your chats</p>}
      {found === null && <Alert title="Your chats did not load. Reload the page." />}
      {found?.trips.length === 0 && !found.more && <p>No chats yet. Your first message starts one.</p>}
      {[...byDay].map(([day, rows]) => (
        <div key={day} className="space-y-near">
          <h4 className="text-small font-semibold">{day}</h4>
          <ul aria-label={day} className="space-y-near">
            {rows.map((row) => (
              <li key={row.trip_id} className="flex items-center gap-part">
                <Chat row={row} onOpen={() => attempt(onOpen(row.trip_id), "The chat did not open.")}>
                  <span className="line-clamp-2 text-small">{row.said}</span>
                </Chat>
                <button
                  type="button"
                  className={TEXT_KEY}
                  aria-label={`Delete ${title(row.trip)}`}
                  onClick={() =>
                    window.confirm("Delete this chat and its trip? You cannot get them back.") &&
                    attempt(remove(row.trip_id), "The chat was not deleted.")
                  }
                >
                  Delete
                </button>
              </li>
            ))}
          </ul>
        </div>
      ))}
      {found?.more && (
        <button type="button" className={OUTLINE} onClick={() => attempt(more(), "The older chats did not load.")}>
          Show more
        </button>
      )}
    </section>
  );
}

/** Who is logged in, and the way out. */
function Account({ email, onOut }: { email: string; onOut: () => void }) {
  const [error, setError] = useState("");

  function leave(call: () => Promise<void>, failed: string) {
    call()
      .then(onOut)
      .catch(() => setError(failed));
  }

  function remove() {
    if (!window.confirm("Delete your account, all your trips and all your bookings? You cannot get them back.")) return;
    leave(accountApi.remove, "The account was not deleted. Try again.");
  }

  return (
    <section aria-label="Your account">
      <p className="break-words">Logged in as {email}</p>
      <div className="flex flex-wrap gap-x-part">
        <button
          type="button"
          className={TEXT_KEY}
          onClick={() => leave(accountApi.logOut, "You are not logged out. Try again.")}
        >
          Log out
        </button>
        <button
          type="button"
          className={TEXT_KEY}
          onClick={() => leave(accountApi.logOutEverywhere, "You are not logged out. Try again.")}
        >
          Log out everywhere
        </button>
        <a href="/v1/agent/me/data" download className={TEXT_KEY}>
          Download my data
        </a>
        <button type="button" className={TEXT_KEY} onClick={remove}>
          Delete account
        </button>
      </div>
      {error && <Alert title={error} />}
    </section>
  );
}

export function Profile(props: Chats & { account?: { email: string; onOut: () => void } }) {
  const { account, ...history } = props;
  return (
    <div className="space-y-apart">
      <PageTitle>Profile</PageTitle>
      {account ? (
        <Account {...account} />
      ) : (
        <p className="text-pretty">There is no login yet. Everyone who can open this page sees the same chats.</p>
      )}
      <a href="#bookings" className={TEXT_KEY}>
        Your bookings
      </a>
      <History {...history} />
    </div>
  );
}

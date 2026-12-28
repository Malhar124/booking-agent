# ADR-018: BookingDesk on Vercel, with the script and no local model

## Status
Accepted. Deployed on 2026-12-17 with the Travelpayouts and the HasData key. The database in `/tmp` is
replaced by [ADR-026](026-a-hosted-database.md).

## Date
2026-12-17

## Context
BookingDesk must open from any computer. ADR-015 prepared a server of our own, because the local
model needs Apple Silicon. Vercel runs Python functions with no such chip and no lasting disk. The
planner `script` (ADR-017) reads a message with rules, so it needs no model, no SchemaGate and no
SGD data.

## Decision
**One function and one set of static files.** `deploy/vercel/build.sh` makes `deploy/vercel/out` with
the built page, `agent/`, two files of `gateway/` and the pinned packages. Only this folder goes to
Vercel. The CLI uploads what is in a folder, also files that git ignores, so a deploy from the
repository could send `.env`.

**Vercel does the login.** Deployment Protection is set to "All Deployments", so only members of the
Vercel account open the address. `USER_HEADER` stays empty: no web server of ours sets that header,
so a client could choose its value.

**The database is in `/tmp`.** We accept that a trip is lost when the instance stops. The page says so
and starts a new trip.

## Alternatives considered
- **A hosted database:** keeps trips and the count of paid credits. Needed before other people use the
  address; too much for a prototype with one user.
- **The server of ADR-015:** keeps the classic agent. It needs a computer that is always on.

## Consequences
- Our own count of paid credits starts at 0 in each new instance, so `HASDATA_DAILY_CREDITS` and
  `USER_DAILY_CREDITS` are no firm limits there.
- `HASDATA_MONTHLY_CREDITS` holds (changed 2026-12-28): before each paid search the agent asks HasData
  how many credits the key has used. This call takes no credits and about 1 s. The month is that of the
  HasData account, and all uses of the key count. With no answer there is no paid search. Searches at
  the same moment can pass the limit by one search each.
- A run ends after 100 s with the plan that it has (`RUN_S`), before Vercel ends the function at 120 s.
- Two requests can reach two instances. Then a trip is not found, or Stop has no effect.
- Vercel has Python 3.12 and later, the repository uses 3.11. The package is checked on 3.13.
- The classic agent does not work there (`PLANNER=classic` needs the model).

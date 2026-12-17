# ADR-018: BookingDesk on Vercel, with the script and no local model

## Status
Accepted. Deployed on 2026-12-17 with no API key: searches give links to Aviasales and Booking.com.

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
- The count of paid credits starts at 0 in each new instance. `HASDATA_DAILY_CREDITS` and
  `HASDATA_MONTHLY_CREDITS` are then no firm limit; the limit of the HasData account is.
- Two requests can reach two instances. Then a trip is not found, or Stop has no effect.
- Vercel has Python 3.12 and later, the repository uses 3.11. The package is checked on 3.13.
- The classic agent does not work there (`PLANNER=classic` needs the model).

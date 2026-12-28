# ADR-026: A hosted database, Supabase Postgres in Mumbai

## Status
Accepted by the owner on 2026-12-28. Changes the database part of [ADR-018](018-bookingdesk-on-vercel.md).

## Date
2026-12-28

## Context
On Vercel the trips were in a file in `/tmp`. A deploy or a restart deleted them, two instances did not
see the same trips, and each instance counted the paid credits from 0. The owner wants a free plan.

## Decision
**Supabase Postgres, free plan, in Mumbai (`ap-south-1`)**, the city of the Vercel function. `DATABASE_URL`
turns it on. With no `DATABASE_URL` the agent uses the SQLite file, as before: one user on one computer
needs no server and no account.

**One text of SQL for both** (`agent/db.py`). The tests of the API run on both databases in CI.

**One save at a time, for all servers.** Each transaction first takes the same lock
(`pg_advisory_xact_lock`). SQLite works the same way. So the limits, the delete of an account and the
delete after 30 days need no locks of their own, and stay right with many servers.

**A new connection for each use, and no pool.** Vercel freezes a function between requests, and a
connection in a pool can die in that time: the next request then hangs
([Supabase](https://supabase.com/kb/troubleshooting/troubleshooting-connect_timeout-or-hanging-queries-in-vercel-serverless-functions-775f92)).
Supabase has a pool of its own in front of the database, on port 6543. It knows no prepared statements
and no pipelines there ([Supabase](https://supabase.com/docs/guides/database/connecting-to-postgres)),
so the agent uses none.

**A login of its own** (`deploy/supabase.sql`). It can use the schema `desk` and nothing else. Supabase
shows the schema `public` through its Data API, so the agent refuses to start there. That is what happens
with the address that the dashboard gives, which has the login `postgres`.

**The server must prove its name** (`sslmode=verify-full`) when it is on another computer. Supabase signs
with its own root certificate: `deploy/vercel/supabase-ca.crt`, public, valid until 2031-04-26.

## Alternatives considered
- **Neon:** 1 GB free, and no region in Mumbai.
- **Turso:** SQLite, 5 GB, in Mumbai. Its Python driver was at version 0.1.0.
- **Postgres also on one computer:** one database in place of two. But then nobody can start the app or
  its tests without a Postgres server.
- **Row locks in place of one lock:** more saves at the same time. Each limit and each delete then needs
  its own proof. Do this when saves wait for each other.

## Consequences
- Trips stay after a deploy, for `KEEP_DAYS` days. All instances share the trips and the count of credits.
- **Supabase pauses a free project after about 7 days with little use.** It sends an email about one week
  before ([Supabase](https://supabase.com/docs/guides/platform/free-project-pausing)). Then the agent does
  not start, and the page says that BookingDesk does not work at the moment. "Resume project" in the
  dashboard brings all data back, for up to one year.
- The free plan lists no daily backups to restore
  ([Supabase](https://supabase.com/docs/guides/platform/backups)). A deleted trip cannot come back.
- Postgres clears the place of a deleted row some time after the delete, not in the same moment as our
  SQLite file does.
- **Still in the memory of one server:** the Stop key, "this trip is busy", and the lock that lets one
  search of a trip wait for the other. With two instances, Stop can have no effect, and the later save of
  the same trip wins.
- There is no login, so all people who can open the address share the trips, and now for 30 days. Keep the
  address closed until each user has an account.
- The agent makes missing tables, but it changes no table that exists. A new column needs its own step:
  first add it, then use it, and remove the old one in a later version.

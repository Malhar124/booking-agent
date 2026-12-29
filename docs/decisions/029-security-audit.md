# ADR-029: What the security audit changed

## Status
Accepted by the owner on 2026-12-29.

## Date
2026-12-29

## Context
An audit of the whole project found no way to read or change the trips of another user. It found requests that
cost too much, logins that lived too long, and no backup. The app will get more users one day.

## Decision
**One shared entry for all HTTP programs** (`gateway/middleware.py`): a largest size of a request (64 KB for
BookingDesk, 1 MB for the others), no change from the page of another website, errors that do not repeat the
input, and `Cache-Control: no-store`. The rule about other websites is the one of
[Go](https://pkg.go.dev/net/http#CrossOriginProtection). The size limit is a part of FastAPI.

**A request has known fields only.** An unknown field is an error, and each list has a largest length.

**A public address does not start without a login.** With `LOGIN` missing, all visitors were the same user, and
each could read the trips of all. One deleted setting was enough. Now `ALLOWED_HOSTS` with a public name needs
`LOGIN` or `USER_HEADER`. This replaces the way back to "no login" of ADR-027.

**A login ends after 7 days with no use, and always after 30.** `browsers.expires` has both dates in one text, so
the live database needs no change, and a login from before goes on. "Log out everywhere" is in the profile.

**The login with Google uses PKCE too.** The cookie has the proof, and Google gets only its hash, which is also
the `state`. [Google lists S256](https://accounts.google.com/.well-known/openid-configuration). Its pages for
servers with a secret do not ask for it.

**A run saves only when nobody saved the trip since.** Locks are for one server. A run compares `updated` in the
same transaction, and ends with "This trip changed in another window".

**A backup is a small program of ours** (`deploy/backup.py`), because `pg_dump` is not on this computer. It has no
logins, so a restore gives no old login back.

**A user can download all of their data.** It is the same as what the page can show.

**gitleaks looks for keys and passwords** in each commit before it is made, and in the whole history in the CI.
GitHub runs CodeQL on each push.

**The linter looks for security faults** (the rules of Bandit in ruff). Four files build SQL from constants and have
an exception with the reason, in `pyproject.toml`.

## Accepted risks
- **One account can use the credits of all.** 60 a day of 500 a month: 9 days. The owner wants no lower limit
  while nobody else uses the app. Decide again before the address opens.
- **Edits of a trip have no limit for a day.** Each one is small now (64 KB at most) and changes the same row.
- **Nobody gets an alert.** The log has refusals and logins, but a person must read it.
- **The build on Vercel checks versions and no hashes.** Its installer runs `uv add -r`, which took a wrong hash
  with no error in a test on 2026-12-29. A file on PyPI cannot be replaced under the same version.
- **`/healthz` is public** and shows which services the app uses. The page needs it before the login.
- **`used` has a hash of the network address.** Somebody with the database could find an IPv4 address from it. It
  goes at the first count of a later day.
- **Two known faults in tools for benchmarks** (diskcache, pillow) have no fix. The live app has neither.
- **A key with the right form still costs one question to the database.** Only a limit in front of the app, in the
  firewall of Vercel, can stop a flood.

## Consequences
- A program that sends unknown fields gets 422. `/docs` and `/openapi.json` of the agent are gone.
- A new inline style or script does not work: the browser test runs with the headers of the public address.
- The actions of the CI have commits in place of tags. To update one, change the commit and its comment.

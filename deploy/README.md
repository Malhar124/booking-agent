# BookingDesk on a public address

Two ways: [Vercel](#vercel) with the script, or [a server of your own](#a-server-of-your-own) that can
also run the local model.

## Vercel

Status: deployed on 2026-12-17 with both travel keys. The reasons and the limits are in
[ADR-018](../docs/decisions/018-bookingdesk-on-vercel.md). Do the steps in this order: the first
deploy of a project goes to its production address.

```bash
sh deploy/vercel/build.sh                        # makes deploy/vercel/out, the only files that go up
cd deploy/vercel/out
vercel login
vercel project create bookingdesk
vercel project protection enable bookingdesk --vercel-authentication --deployment-type all
vercel link --project bookingdesk
```

1. `vercel project protection status bookingdesk` must show `all`. The standard setting leaves the
   production address open.
2. Add the keys: `vercel env add TRAVELPAYOUTS_TOKEN production --sensitive`, and `HASDATA_API_KEY` for hotel
   prices. Each hotel search costs 10 credits, each Google Flights search 15.
3. Add the database, see [Supabase](#supabase).
4. `vercel deploy --prod`
5. Open the address in a private window: Vercel must ask for a login. Then log in, open `/healthz`,
   and search one flight. A key works only after the next deploy.

For a later version, run `build.sh` and step 4 again. `vercel curl <address>` tests the closed address
from a terminal, but it makes a bypass secret in the project. Delete that secret after the test:
Settings, Deployment Protection, Protection Bypass for Automation.

To go back: `vercel rollback`. To close the address: `vercel project rm bookingdesk`.

### Supabase

The trips are in a Postgres on Supabase, free plan, Mumbai
([ADR-026](../docs/decisions/026-a-hosted-database.md)). Without it, each deploy deletes all trips.

1. Make a project in the region `ap-south-1`. Run `deploy/supabase.sql` in its SQL editor.
2. Give the login a password: `alter role bookingdesk password '...'`. Take a long random one with
   letters and digits only, because other characters need a code in the address.
3. The address is the "Transaction pooler" of the dashboard (Connect), with our login in place of `postgres`:
   `postgresql://bookingdesk.<project>:<password>@<pooler>:6543/postgres`
4. `vercel env add DATABASE_URL production --sensitive`, paste the address, and deploy.
5. `/healthz` must say `"database": "postgres"`.
6. Run the last block of `deploy/supabase.sql` (`do $$ ... end $$;`) in the SQL editor. It turns on row level
   security for each table that the app made. Do it again after a version that adds a table.

When the page says that BookingDesk does not work, look at the project first: Supabase pauses a free one
after about 7 days with little use. "Resume project" in the dashboard brings all trips back.

To go back to the time before the database: `vercel env rm DATABASE_URL production`, and deploy. The trips
stay on Supabase.

#### Backup

The free plan of Supabase keeps no backups. Make one before each deploy, and once a week:

```bash
uv run python -m deploy.backup                                  # data/backups/bookingdesk-<time>.json
uv run python -m deploy.backup restore data/backups/<file>      # only into an empty database
```

A version that adds a table (such as `bookings`) can make a backup only after its first start. So make the
backup before that deploy with the old version: `git checkout <old commit>` first.

The file has the messages of the users. Do not send it to anybody and do not put it in a cloud folder. The
next backup deletes the ones above 30 days, and the page Privacy says so. After a restore each user must log
in again, and trips that were deleted since the backup are there again: delete them once more.

To move to a new project: do steps 1 to 3 of [Supabase](#supabase), put the new address in
`data/supabase.env`, run `restore`, and then do steps 4 to 6.

### Log in with Google

Each Google account gets its own trips ([ADR-027](../docs/decisions/027-log-in-with-google.md)). Without it,
all who can open the address see the same trips.

1. Open the [Google Auth Platform](https://console.cloud.google.com/auth/overview), make a project, and
   press "Get started". The audience is "External". Only the owner of the Google account can do this.
2. Open "Clients", "Create client", type "Web application". Add these two "Authorized redirect URIs". Each
   character counts:
   - `https://<the address of the app>/v1/agent/login/google/done`
   - `http://localhost:5174/v1/agent/login/google/done`, to try it on this computer

   When Google asks for an authorized domain, add the address of the app, without `https://`.
3. Google shows the secret only once. Download the JSON file and save it as `data/google-client.json`. Git
   ignores that folder.
4. Try it here first: put `LOGIN=google` and the two values in `.env`, and start BookingDesk.
5. Add `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` (`--sensitive`), `PUBLIC_URL` (`https://...`, the same
   address as in step 2) and `LOGIN` (`google`) with `vercel env add <name> production`, and deploy. When
   one is wrong, the app does not start, and its log says which one.
6. `/healthz` must say `"login": "google"`.

When Google says `redirect_uri_mismatch`, the address in step 2 is different. A change there can need from
5 minutes to a few hours. When the page says "You are not logged in", look for `google_refused` in the log.

Without `LOGIN` the app does not start on a public address: each visitor would read the trips of all.

### Open it to other people

Not done yet. The reasons are in [ADR-028](../docs/decisions/028-open-only-the-main-address.md).

- [ ] 1. `/healthz` says `"login": "google"`, and `"contact"` has an address (`CONTACT_EMAIL`). Each visitor
      sees that address.
- [ ] 2. The pages Privacy and Terms are right. A person who knows the law read them.
- [ ] 3. Open the main address only. **Never use `disable`**: it opens all old versions too. Those have no
      login, most have the paid key, and two use the same database.

      vercel project protection enable bookingdesk --vercel-authentication --deployment-type standard

- [ ] 4. Check in a private window: the main address shows "Log in". The address of an old version
      (`vercel ls bookingdesk`) must ask for the Vercel login.
- [ ] 5. Read the log after the first hour, and `available` credits at HasData after the first day.

To close it again, at once and with no deploy:

      vercel project protection enable bookingdesk --vercel-authentication --deployment-type all

While it is open, do not go back to a version from before 2026-12-29 (`443b846`): it has no login. Close the
address first.

## A server of your own

Status: prepared, not deployed. Nobody has run `deploy/Caddyfile` yet, so step 5 checks it first.
The reasons are in [ADR-015](../docs/decisions/015-a-public-address.md).

```
browser --HTTPS, login--> Caddy :443 --X-Desk-User--> agent 127.0.0.1:8003 --> gateway :8000 --> worker :8002
```

Only Caddy is open to the internet. The local model needs an Apple Silicon computer, so that
computer is the server.

### Before the first start

- [ ] 1. A domain name points to the server, and ports 80 and 443 are open. Caddy needs both to get
      the certificate.
- [ ] 2. Ports 8000 to 8003, 5173 and 5174 are closed in the firewall. The agent believes the header
      `X-Desk-User`, so nobody but Caddy may reach port 8003.
- [ ] 3. `.env` on the server has:
      `USER_HEADER=x-desk-user`, `ALLOWED_HOSTS=["localhost","127.0.0.1","desk.example.com"]`, and the
      limits `USER_DAILY_MESSAGES`, `HASDATA_DAILY_CREDITS` and `KEEP_DAYS`.
- [ ] 4. `deploy/users.caddy` has one line for each user: the name and the output of
      `caddy hash-password`. Use a random password of 20 characters or more: Caddy does not limit
      wrong logins. Git ignores this file.
- [ ] 5. `pnpm --dir desk build`, then
      `DESK_HOST=desk.example.com caddy validate --config deploy/Caddyfile`.
- [ ] 6. Tell the users what happens to their words: they stay `KEEP_DAYS` days on the server, the
      Delete key removes a conversation at once, and a question that needs no search goes to the
      Gemini API when `GEMINI_API_KEY` is set.
- [ ] 7. `make test` and `make lint` pass on the version that you start.
- [ ] 8. Copy `data/agent.db` when it has conversations that you want to keep.

### Start

```bash
uv run honcho start gateway worker agent
DESK_HOST=desk.example.com caddy run --config deploy/Caddyfile
```

Then check from another network:

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://desk.example.com/            # 401
curl -s -u anna https://desk.example.com/healthz                              # "model": "ok"
curl -s -m 5 http://desk.example.com:8003/healthz                             # no answer
```

Let one user work with it for a day before you add the others. The agent writes one `turn` line for
each message, with the time of each step and the error. The model reads one message at a time: with
about 5 s for each, more than a few users at once must wait.

### Stop, or go back

1. Stop Caddy. The address is closed at once, and nothing else changes.
2. Start the earlier version. A version from before this one cannot save in a database with owners:
   `sqlite3 data/agent.db 'ALTER TABLE sessions DROP COLUMN user'`
3. If a key could be known to others, make a new one at the service before the next start.

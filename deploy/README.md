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

When the page says that BookingDesk does not work, look at the project first: Supabase pauses a free one
after about 7 days with little use. "Resume project" in the dashboard brings all trips back.

To go back to the time before the database: `vercel env rm DATABASE_URL production`, and deploy. The trips
stay on Supabase.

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

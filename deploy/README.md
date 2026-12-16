# BookingDesk on a public address

Status: prepared, not deployed. Nobody has run `deploy/Caddyfile` yet, so step 5 checks it first.
The reasons are in [ADR-015](../docs/decisions/015-a-public-address.md).

```
browser --HTTPS, login--> Caddy :443 --X-Desk-User--> agent 127.0.0.1:8003 --> gateway :8000 --> worker :8002
```

Only Caddy is open to the internet. The local model needs an Apple Silicon computer, so that
computer is the server.

## Before the first start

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

## Start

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

## Stop, or go back

1. Stop Caddy. The address is closed at once, and nothing else changes.
2. Start the earlier version. A version from before this one cannot save in a database with owners:
   `sqlite3 data/agent.db 'ALTER TABLE sessions DROP COLUMN user'`
3. If a key could be known to others, make a new one at the service before the next start.

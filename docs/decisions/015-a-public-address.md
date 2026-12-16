# ADR-015: A public address, with the login in the web server

## Status
Accepted. Prepared, not deployed.

## Date
2026-12-16

## Context
BookingDesk runs for one user on one computer, and its programs listen on 127.0.0.1 only. A public
address needs HTTPS, a login, a limit for each user, and conversations that other users cannot read.
Before this change, each person who knew a session ID could read and change that conversation.

## Decision
**A web server does the login.** Caddy gets the certificate, asks for a name and a password, serves
the built page, and sends the name to the agent in the header `X-Desk-User`. It sets this header
itself, so a value from the client does not arrive. `deploy/Caddyfile` has the file and
`deploy/README.md` the steps, with the way back.

**The agent knows users, but no passwords.** `USER_HEADER` names the header. When it is set:
- a request with no user gets 401;
- a conversation belongs to the user who started it, and is 404 for each other user;
- each user has `USER_DAILY_MESSAGES` (100) messages a day. The count is in the database, so a
  restart does not reset it.

When it is empty, nothing changes: one user, no login, no limit.

## Alternatives considered
- **Login in the agent:** rejected. Password storage, sessions, reset and lockout are code that this
  project does not need to own.
- **A login service (OAuth):** better for users who sign up by themselves. It needs an account at a
  provider. Caddy can be exchanged for it later: the agent reads only a header.
- **A hosted database with access rules for each row:** rejected. The data is on the computer that
  runs the model.

## Consequences
- Nobody has run `deploy/Caddyfile`: Caddy is not on the computer where it was written. Step 5 of the
  checklist checks it.
- The agent believes the header. A program on the server that can reach port 8003 can be any user.
- Caddy does not limit wrong logins, so the passwords must be long and random.
- The limit of paid searches is for all users together: one user can use all of it in a day.
- The model reads one message at a time. More than a few users at once must wait.
- The table `sessions` has a new column, `user`. A version from before it cannot save in that
  database until the column is removed. The command is in `deploy/README.md`.

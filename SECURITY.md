# Security

## Report a problem

Do not open a public issue. In this repository, open **Security > Report a vulnerability**. Only the owner
sees the report.

## What must be safe

The trips, messages and bookings of the users, their email addresses, their logins, and five secrets: the password of
the database, the secret of the Google login, and the keys for HasData, Travelpayouts and Gemini.

## Who can do what

| Who | Can do |
|---|---|
| A visitor with no login | Read the page and `/healthz`. Start a login with Google. Nothing else. |
| A user | Read, change, download and delete their own trips, bookings and account. Nobody else's. |
| The owner | All, through Vercel, Supabase and GitHub. The app itself has no admin page and no admin role. |

## Where untrusted data comes in

| Border | What protects it |
|---|---|
| Browser to app (Vercel) | Each route needs a login, if it is not in the list below. Each query has the user in it. A request has a largest size, known fields only, and is refused when another website sends it (`gateway/middleware.py`). |
| Ticket to app | The browser opens a PDF, in a worker of its own with a time limit (`desk/src/pdf.ts`): the server gets only text, never a file. Largest size 20,000 characters, read by rules only (`agent/ticket.py`), never kept or logged. The app keeps no name and no PNR ([ADR-035](docs/decisions/035-help-after-the-booking.md)). |
| Google to app | One-time code, proof in a cookie (PKCE), `state`, `nonce`, audience and age are checked (`agent/google.py`). |
| Price services to app | Fixed addresses only, never one from a user. A link to a seller must have `https`. |
| App to database | Own role with one schema, TLS with a checked certificate, values only as parameters, short time limits. |
| Model to app (SchemaGate, and `PLANNER=classic`) | The answer is data. It must match a schema, and no answer is run as code or SQL. |
| Packages and actions | Versions from the lock files, no install scripts of npm packages (the default of pnpm), actions by commit, a check for known faults in the CI. |

SchemaGate (gateway, worker, mock cloud, console) has **no login**. It is for one computer: it listens on
`127.0.0.1` and accepts local host names only. Do not put it on a public address.

## Routes with no login

`/healthz`, `/v1/agent/login/google`, `/v1/agent/login/google/done`, and with `LOGIN=email` (this computer
only) `/v1/agent/login` and `/v1/agent/login/confirm`. The list is `OPEN` in `agent/tests/test_accounts.py`. A
test fails when any other route answers without a login.

## Accepted risks

They are in [ADR-029](docs/decisions/029-security-audit.md), each with the reason. Read them again before the
address opens to other people.

## When a secret or data leaks

1. **Close the address** at once. This needs no deploy:
   `vercel project protection enable bookingdesk --vercel-authentication --deployment-type all`
2. **Replace the secret where it was made**, then in Vercel (`vercel env rm`, `vercel env add`), and deploy:

   | Secret | Where |
   |---|---|
   | Database | Supabase, SQL editor: `alter role bookingdesk password '...'` |
   | Google login | Google Cloud, Clients: add a new secret, deploy, then delete the old one |
   | HasData, Travelpayouts, Gemini | The account page of each service |

   A secret in git stays in git. To delete the file is not enough: replace the secret first.
3. **End all logins**, when the database or a cookie can be in wrong hands: `delete from desk.browsers;`
4. **Delete old versions in Vercel.** They keep the old settings.
5. **Find out what happened.** The log of Vercel has `refused`, `login`, `logout` and `account_deleted`, with a
   request number and no names. Supabase has a log of its own. Save both, because they go after a short time.
6. **When data of users is lost or read by others,** ask a person who knows the law on the same day. The law can
   set a time to tell the users and the authority.
7. **Write a test** that fails with the hole, then close it.

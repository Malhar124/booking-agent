# ADR-023: Accounts with a login link

## Status
Accepted for one computer. A public address uses Google: [ADR-027](027-log-in-with-google.md).

## Date
2026-12-26

## Context
Phase F of `next.md`: login, a users table, request limits. Only the owner can change a trip. Phase G
(price watches) must know who to write to, so the app needs an email address.

## Decision
**A link by email, and no password.** `LOGIN=email` turns it on. The default is off: one user on one
computer, as before.

1. `POST /v1/agent/login` makes a link that works once, for 15 minutes. One address gets 5 a day.
2. The link opens the page. Its key is after the `#`, so the browser does not send it to a server.
3. The user presses "Log in to BookingDesk". Only then the page sends the key. So a mail scanner that
   opens each link does not use it up, and a link from another person does not log anybody in unseen.
4. The browser gets a cookie for 30 days. No script can read it and no other site can use it.

**The database has hashes only.** A copy of it logs nobody in.

**Each path of the API asks for the login.** A test goes through all paths, also those of later.

**Limits for each user, each day:** 100 messages and 60 paid credits. The limit of the app (100 a day,
500 a month) stays above them. A search counts for both or for none. When two users ask for the same
search in 30 minutes, only the first one pays.

**The ID of a user is a hash of the address.** So a user who deletes the account and comes back does not
get new limits on that day.

**Delete account** removes the address, the logins, the trips and their facts at once. An address with no
login and no trip is also forgotten, after 30 days at most, at the next run.

## Alternatives
- **A password:** it needs a reset by email too, and a leak hurts the user on other sites.
- **Google login:** good later, but the owner must first make a Google Cloud client. Built on 2026-12-29.
- **A login service (Clerk, Auth0):** the addresses go to one more company, and a test needs a network.

## Limits
- **The link goes to the log of the agent.** The settings refuse a `PUBLIC_URL` that is not this computer.
- The 5 links a day to one email address count for each network address that asks, and one network address
  gets 20 links a day (added 2026-12-28). So nobody uses up the links of another person. When the links go
  out by email, an address also needs a limit for all networks together, against floods of mail.
- With `LOGIN=off`, the limits of a user count for each network address. The table has a hash of the
  address, for one day. This computer has no limit.
- Trips from before the login have no owner. They show again with `LOGIN=off`, and go after 30 days.
- "Profile" has the account and all chats, 20 at a time (added 2026-12-29). With `LOGIN=off` it says that
  all who can open the page see the same chats.
- A hash of an address can be guessed by who has the database and a list of addresses.

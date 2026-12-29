# ADR-027: Log in with Google

## Status
Accepted by the owner on 2026-12-29. Built and tested with a stand-in for Google. Not on the public
address yet: the owner must first make a client at Google (deploy/README.md).

## Date
2026-12-29

## Context
On the public address all visitors saw the same chats, because the login link of
[ADR-023](023-accounts.md) goes to a log and works on one computer only. The app sends no email.

## Decision
**`LOGIN=google`: OpenID Connect, the flow for a server with a secret** (`agent/google.py`), with no new
library. The page has one key, "Continue with Google". The rest of ADR-023 stays: the cookie for 30 days,
the limits of each user, "Delete account".

**The person is the number of the Google account (`sub`), never the address.** An address can go to
another person, who must not get the old trips
([Google](https://developers.google.com/identity/openid-connect/openid-connect)). The table has a hash of
the number and the last address, in the columns of before. So the database needs no change.

**We ask for `openid email` only.** No name, no photo, no access to mail or files. This also means that
Google shows no warning and needs no list of test users
([Google](https://support.google.com/cloud/answer/15549945)).

**A login ends only in the browser where it began.** A random key goes into a cookie for 10 minutes and
to Google as `state`, and its hash as `nonce`. Without this, a link from another person could log somebody
in to the account of that person. This cookie is `SameSite=Lax`: with `Strict`, the browser does not bring
it back from Google (the browser test shows it).

**We check who the ID token is for, its age and its nonce, and not its signature.** It comes from Google
itself over HTTPS, and Google says that this is enough. A token from a browser would need the signature.

**The login begins at `PUBLIC_URL`.** Each deploy also has an address of its own on Vercel, and Google
sends the browser to one address only.

**Only the chosen login is open.** With Google, the paths of the login link answer 404.

## Alternatives
- **Google's own button (a script from Google):** Google recommends it. It loads a script from another
  company in each visit, and the page allows scripts of its own only.
- **Supabase Auth:** it also needs a client at Google, and a second kind of user next to ours.
- **Email links:** they need a sender of email, a domain, and limits against floods of mail.
- **A library (Authlib):** two requests need no library.

## Limits
- **The key has no Google logo.** Google's rules for the button want the logo in colour, and Google checks
  that when an app asks for verification. We need no verification for the address alone, but without it
  Google shows our web address in place of the name BookingDesk.
- Anybody with a Google account can log in, when they can open the page. The Vercel login is still in front.
- Trips from before the login have no owner. They do not show, and go after 30 days.
- A log out ends the login here, and not at Google.
- A person who takes back the permission at Google stays logged in here for up to 30 days.
- One network address gets 100 logins a day, so that nobody makes Google block our client.
- The log of the host can have the address of the last step with its code. The code works once, and only
  together with our secret.

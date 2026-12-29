# ADR-028: Open only the main address to other people

## Status
Proposed. The address is still closed: the owner decides when it opens.

## Date
2026-12-29

## Context
BookingDesk has a login with Google ([ADR-027](027-log-in-with-google.md)). The login of Vercel still stands in
front of all addresses, so nobody but the owner gets in. Other people can use the app only when that goes.

Vercel keeps each old version at an address of its own. On 2026-12-29 there were 18 old ones, and 12 of them
answered: none has a login, 9 have the paid key, and 2 use the same database. When Vercel Authentication is
switched off, all of them open ([Vercel](https://vercel.com/docs/deployment-protection/methods-to-protect-deployments/vercel-authentication)).

## Decision
**Use "Standard Protection", never "off".** It opens the production domain, and keeps each other address behind
the login of Vercel ([Vercel](https://vercel.com/docs/deployment-protection#standard-protection)). The steps,
the check and the way back are in `deploy/README.md`.

**The login page says what the app is**, and that a login means "yes" to Privacy and Terms. A stranger saw
"Log in" and nothing about the reason.

**Privacy says why the app keeps data**, and what Google's part is used for. **Terms ask for an age of 18**: the
rules in India want the agreement of a parent for a child
([PIB](https://static.pib.gov.in/WriteReadData/specificdocs/documents/2025/nov/doc20251117695301.pdf)).

## Alternatives considered
- **Delete the old versions:** not needed with Standard Protection, and the way back would be gone.
- **A list of invited addresses in the app:** more code. Take it when the number of people must stay small.

## Consequences
- **The paid searches are few.** 500 credits a month are 50 hotel searches for all people together, and 100 a
  day are 10. One person can take 60 a day. After that the app says that there are no searches left.
- **It must stay free.** The Hobby plan is for "personal or non-commercial use"
  ([Vercel](https://vercel.com/legal/terms)). A commission from a seller would end that.
- **The data rules of India start in steps, over 18 months from November 2025.** They want a contact address,
  the purpose in plain words, and an answer to a request in 90 days (PIB, above). A person who knows the law
  must read the texts before then.
- Search engines are still told to stay away (`X-Robots-Tag: noindex`).

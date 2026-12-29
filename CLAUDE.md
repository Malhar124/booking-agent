# BookingDesk and SchemaGate

Commands are in the README, part "Commands". Decisions are in `docs/decisions/`.

## Security rules

Read `SECURITY.md` before you change a route, a login, a query, a setting or a deploy file.

- **A new route needs a login.** Use `Depends(user_of)` or `Depends(limited)`. A public route goes into `OPEN` in
  `agent/tests/test_accounts.py`, with a reason.
- **Each query of a user's data has `"user" = ?`.** Test it with a second user: the answer is 404.
- **Values go into SQL only as `?`.** Only constants of the code can be parts of the text.
- **A request model comes from `Body`**, so an unknown field is an error. Each text and list has a largest length.
- **The server decides.** A check in the page is only for comfort.
- **The app never asks an address that a user or a model gave.**
- **No secret in code, logs, errors, tests or commits.** A secret setting is a `SecretStr`, and it goes into
  `.env.example` with no value.
- **A log line has no message, name or address of a person.**
- **Wrong settings stop the start.** A missing setting must never open something.
- **No HTML from data** (`dangerouslySetInnerHTML`), and no new inline script or style: the browser refuses it.
- **An action in the CI has a commit, not a tag.** A new package needs a reason.
- **Never turn off a test, a lint rule or a check to make something pass.**
- **Ask the owner before** a deploy, a change of the live database, a new key, or opening the address.

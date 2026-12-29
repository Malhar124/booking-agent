# ADR-025: Icons next to words, and small text at 14 px

## Status
Accepted by the owner. Changes [ADR-006](006-two-tone-desk.md), which removed all icons. Extends
[ADR-024](024-space-lines-and-presses.md).

## Date
2026-12-28

## Context
The audit of ADR-024 found three places where the page did not show what it knows:

- Nothing showed that "Why this plan" and three other titles open and close.
- Not met and Not checked had the same hollow dot. They ask for different actions.
- "Open on Aviasales" opens a new tab, and only a screen reader heard it.

Dates, sources and checks were 13 px, and they are what a user compares before a payment.

## Decision
An icon always stands next to its word, never alone. A screen reader hears the word only.

| Icon | Where |
|---|---|
| Arrow down, or up when open | each title that opens (`Fold`) |
| Check, cross, question mark | Met, Not met, Not checked |
| Arrow to the top right | each link that opens a new tab |
| Arrow from a line, map pin, moon | From, To (and the City of a stay), Nights |

The three details of the trip have their icon when they are known. While one is missing it has the hollow
dot, as all other details, so "hollow" still means "missing" everywhere.

The one exception is the logo in "Continue with Google" (2026-12-29, [ADR-027](027-log-in-with-google.md)): it
has the colours of Google, because Google allows no other.

All other icons are in `ICONS` in `desk/src/ui.tsx`: 16 px, a line of 2 px, one tone. Small text is 14 px in a
line of 20 px.

## Alternatives considered

### lucide-react, which the console uses
- Pros: ready icons.
- Cons: a dependency for eight short paths, and its line is 1.3 px at 16 px. Our line is 2 px.
- Rejected.

### Digits of equal width for the prices
- Pros: the amounts line up in a list.
- Cons: Mona Sans then draws a line through each zero, so a price is harder to read.
- Rejected by the owner.

## Consequences
- A plan is about 5% longer on a phone.
- The other details of the trip keep the dot. A new icon needs a decision of the owner first.

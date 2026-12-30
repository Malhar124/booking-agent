# ADR-034: Short messages are written out before the rules read them

## Status
Accepted. Adds to ADR-017 (rules read a message) and ADR-032 (the plan names lost words).

## Date
2026-12-30

## Context
People type a trip in a short form: "flight delhi goa 18 jan", "DEL > GOI 18/21 jan 2pax". Of 197 such
messages with one clear meaning, the reader understood 69. Some numbers were also lost without a word:
"2pax" gave a plan for one traveller, and "after 18:00" and "10k" limited nothing.

## Decision
**One step before the rules writes the short forms out** (`agent/short.py`). "DEL > GOI 18/21 jan 2pax"
becomes "Delhi to Goa 18 to 21 jan 2 people". The rules, and the older planner, did not change for it.

**The owner chose these meanings:**

| The user writes | The app reads |
|---|---|
| "delhi goa" | From Delhi to Goa: the first city is the start |
| "delhi goa mumbai", "delhi & goa" | It asks: one trip has two cities |
| "10k" | A highest price of ₹10,000 |
| "10000", "10-12k", "7pm", "2a" | Not checked: each can mean more than one thing |
| "kal" | Tomorrow: a trip is never in the past |
| "maa", "cal", "del" and other codes that are words | A city next to another city, or in capitals after "from" or "to" |
| "package" | A flight and a hotel |

**A usual wrong spelling is corrected from a table** ("banglore"). For another one, the app asks "Did you
mean Delhi?" before a search, because a wrong city can cost a paid search.

**No number is lost.** A number that no rule used is in the plan as "Not checked". Of "2-3 nights" the plan
uses one number, so it names the words too.

**Only messages of up to 600 characters are written out.** With 2,000 characters of short forms the step
took 0.4 seconds, and all users of one server wait for it.

## Alternatives
- **More patterns in each rule:** the city rules also serve the older planner, and each rule would need
  each short form.
- **A model that reads the message:** see ADR-032.

## Consequences
- `agent/tests/test_short.py` has all the messages. A new short form is a row in the table and a message
  in the test.
- The trip keeps the words as they were written out: "2 people" for "2pax".
- "hotel jaipur udaipur" is now a trip from Jaipur to Udaipur. Before, the app asked.
- A price in another currency ("under $100") limits nothing, and the plan now says so.

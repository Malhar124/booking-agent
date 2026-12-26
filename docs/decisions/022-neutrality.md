# ADR-022: No seller changes the order, and the user asks for a live price

## Status
Accepted. It completes ADR-021: the live price of the chosen flight.

## Date
2026-12-26

## Context
Phase E of `next.md`: no seller can change the order of the plans, and the app says where it looked.
Phase D also left one thing open: a free flight price can be 48 hours old.

## Decision
**The solver cannot see the seller.** `blind()` in `agent/solver.py` removes the seller, the source and
the link from each offer before a rule reads it. The plan gets the full offer back at the end. A tie goes
to the lower total, then the newer price, then the shorter travel time.

**Each plan names its sources.** A source is "checked" only when it answered in this run. A source that
failed, the airline and hotel sites, and the MakeMyTrip site are "not checked". The page says that
"cheapest" is the cheapest of the sources that it checked.

**Advertisements are left out.** HasData gives them in a list of their own. The app does not read it.

**Paid questions run only when the user asks.** `POST /v1/agent/runs` takes `about` ("live" or "sellers")
and `plan` (0 to 2). It is a run like any other, so it has the same owner check, steps, Stop key, ledger
and credit limits. The key on the page says how many paid searches it can use.

- **Check live price: 15 credits.** Google Flights gives all flights of that day. The live prices replace
  the old ones, and code compares all offers of the last run again. So another plan can become the best.
- **Other sellers: up to 45 credits.** `next.md` expected 15. But Google names the sellers only for a
  flight of its own, and for a round trip only after the flight back. That is up to three searches of 15.
  The first one is free of cost when the live price is less than 30 minutes old.

## Measurements
- 40 of 40 trips: the same plans in the same order with other sellers, commissions and advertisements.
- 40 of 40: the source line has the services that answered. The same with each source broken.
- The saved real answers of 2026-12-26 are read correctly: 24 flights, each with the key for the flights
  back, and the seller of 3 hotels.
- One real round trip cost 45 credits: 23 flights, then 5 flights back, then 14 sellers from ₹15,350 to
  ₹17,353. It took 45 s for the live price and 26 s for the sellers. It found a fault: the app dropped
  the only seller with no price, which was the airline itself. Such a seller is now the last in the list,
  with "Price not given".
- The 50 goals stay at 97 of 100.

## Limits
- The seller list was tested with one real round trip only (Delhi to Goa, 10 to 13 February 2027).
- The app cannot open the page of one seller: Google gives a form for it and not a link. The user opens
  the flight on Google Flights and chooses the seller there.
- A round trip of two single tickets is compared with a round trip on Google Flights: the same flight out,
  and a flight back that the user chooses. The two are not the same product.
- The seller prices of a round trip are for the cheapest flight back.
- Neutral means: neutral with what the sources give. Google chooses the 20 hotels on its first page, and
  the app cannot see how.
- "Earns no commission" is true while the links have no partner marker. Change the text of the page
  before a marker is added.

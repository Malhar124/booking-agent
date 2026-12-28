# ADR-016: Rupees, the cities of India, and a result for each wish

## Status
Accepted. Changes ADR-005 (Restaurants), ADR-007 (the sample cities) and ADR-012 (how the page says
what was not checked).

## Date
2026-12-17

## Context
BookingDesk is for travellers in India. A test of the agent on 2026-12-16 found these faults:
- Prices and limits were in US dollars only. "under 40k" and "₹6,000" were not read as limits.
- The place service of Travelpayouts is not documented, and it also answers with names that are only
  a little like the one asked. It read "Goa" as Genoa, "Gurgaon" as Tel Aviv and "Vizag" as Nice, and
  the agent searched those cities.
- The answer named the wishes that nobody checked, but not the ones that are met or not met.
- Restaurants are recorded sample data from 2019. A booking of one looked real.

## Decision
**One currency and one region for the app.** (Changed 2026-12-28: `CURRENCY` is gone. The trip planner of
later says rupees only, so `USD` showed dollars as rupees.) `CURRENCY` (`INR`) and `REGION` (`in`) go to both price
sources, and limits are read in that currency: "under 40k", "Rs. 5,000", "1.5 lakh". A limit in
another currency is not converted. The answer names it as not checked.

**A table of cities answers before the place service.** `agent/cities.py` has the cities of India
with an airport, their old and short names, and a few names elsewhere ("NYC", "Bali"). For any other
name, the service counts only when it returns the same name, or a name that starts with it ("Mexico",
"Mexico City"). Else the agent searches nothing and asks "Did you mean ...?" with the known name that
looks most like it ("Banglore" gives "Bengaluru"), or asks for the city when no name is near. Code
reads the "yes" or "no" to this question, because the local model put the city in the wrong field.
When two cities share a name, the one in `REGION` wins, then the larger one, and the answer says
which one it took.

**Code also reads "from X to Y".** The local model misses a city in some long messages. A city of the
table then fills the empty field, and a value of the model wins. The same rule with the cities of SGD
was right in 1,601 of 1,631 cases. "Is there anything under 4k?" no longer opens all fields: "any" in
a question is no answer, and a city, a day or the nights are never open.

**Each wish has a result.** The state has `checks`: `{wish, result}`, where the result is `met`,
`not met` or `not checked`. A wish is met only when the data of each option shown says it: a flight
that does not name its cabin, or a hotel with no star class, makes it not checked. The free price of
Aviasales is for 1 adult, so for more people the seats are not checked. One exception: that price is
the lowest one and names no cabin, and "Economy class" counts as met for it.

**No restaurants in the app.** `TOPICS` (`hotel`, `flight`) names what the app does. The agent says that
it has no restaurants. The benchmarks keep them. The page has no booking card, because flights and
hotels are booked on their own sites.

A saved conversation in another currency loses its limits, its budget and its results, and goes on.

## Alternatives considered
- **Convert currencies:** rejected. It needs a rate source, and a price on the site would differ.
- **The place service with a "most people ask for it" rule:** rejected. Genoa is asked for more often
  than Goa.
- **A dataset of all airports:** rejected for now. The table covers India, and the service the rest.

## Consequences
- The routes `select` and `confirm` of the agent API have no user in the app. Only the benchmarks and
  their tests need them. They go when the API changes (phase 3 of the plan).
- The documented parameters of Travelpayouts could not be read (HTTP 403). Real calls show that
  `currency=inr` gives rupees and that `market=in` is accepted.
- One real hotel search and one real flight search in rupees (2026-12-17, 25 credits): the flight
  prices were correct. The hotels had no `extractedLowest`, only `extractedBeforeTaxesFees`, so no
  price was shown and a price limit found nothing. The agent now reads that price and says
  "before taxes", and a price limit is "met" only "before taxes".
- Free prices are few on most routes in India. On 2026-12-17, 20 routes had a free price on 5.5 of the
  31 days of January 2027 (median) and on 1.5 days of March. 6 routes had one on more than half of the
  January days (Delhi to Goa, Mumbai, Bengaluru and Varanasi; Mumbai and Bengaluru to Goa), and 2 in
  March. 6 routes had none in March. A search over many dates needs the paid source on the others.

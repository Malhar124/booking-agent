# ADR-005: Search live prices, hand the booking to the site that sells it

## Status
Accepted

## Date
2026-12-15

## Context
BookingDesk showed SGD's recorded options and "booked" them in its own database (ADR-003).
The next step is real flights and hotels. Selling them needs a travel-agent contract, payment
handling and a supplier API. The goal is smaller: show real options and send the user to a
site that sells them. The BookingDesk page also lived inside the SchemaGate console, so the
two products shared one navigation and one design.

## Decision
**Search, then hand off.** A flight or hotel search calls a price API and shows up to 3
options. Each option carries a link to the site that sells it. A booking intent for a flight
or hotel books nothing: it points at the shown option ("Open X on Y to book it"), or at the
options when no single one fits. Restaurants keep the SGD sample data and the Confirm button.

**Providers.**
- Flights: Travelpayouts Aviasales Data API, `GET /aviasales/v3/prices_for_dates`. Free with
  a partner token. Each result has a `link` path on aviasales.com.
- Flights, second source (added 2026-12-16): HasData Google Flights API
  ([docs](https://docs.hasdata.com/apis/google-travel/flights)), 15 credits a search. The agent asks
  it only when Travelpayouts has no option for the trip, so a trip with a recent price costs nothing.
- Hotels: HasData Google Hotels API. The free plan has 1,000 credits a month; a search costs
  10. Each property has a `link` to the hotel or the site that lists it.
- No key, or no result from any source: one search link on Aviasales or Booking.com with the user's place and
  dates, and no options.

**A separate app.** BookingDesk moves from `web/` to `desk/` (port 5174) with its own design. The
first two designs, airport wayfinding and a seat by the window, are gone.
[ADR-006](006-two-tone-desk.md) describes the design now.

## Alternatives considered

### Book through a supplier API
- Pros: the user stays in BookingDesk.
- Cons: payment, refunds and a contract with each supplier.
- Rejected: out of scope for a demo of structured extraction.

### SerpApi for flights and hotels
- Pros: one API for both, with Google Flights and Google Hotels data.
- Rejected: its sign-up needs a phone check that was not available for this project.

### Google Flights as the only flight source
- Pros: live prices, all airlines, the seat class and the number of travellers.
- Cons: 1,000 free credits a month are 66 searches, and hotels use the same credits.
- Rejected: a Travelpayouts search costs nothing, so it stays first.

### Ask for the return flights too
- HasData gives them in a second request with the `departureToken` of one way out (15 more credits
  and more waiting).
- Not done: the link opens the search on Google Flights, where the user chooses the return flight.

### Keep BookingDesk as a page of the SchemaGate console
- Rejected: the console is a developer tool for the gateway; BookingDesk is a product for
  travellers. One page cannot have both designs.

## Consequences
- Flight prices are cached: Travelpayouts returns prices that its users found in the last
  48 hours. A route nobody searched has no price, and the agent then gives the search link.
  First searches with a real token on 2026-12-16, one way, 7 routes on 2 days each: 8 of 14 had a
  price. For the whole month, all 14 had prices. `market=us` gave the same counts.
- The API groups by day, so a one-way search returns only the cheapest ticket of that day
  ([docs](https://support.travelpayouts.com/hc/en-us/articles/203956163-Aviasales-Data-API)). A
  named airline is found only if it is the cheapest; if not, the agent asks Google Flights.
  `search_by_price_range` is no better: it takes no date and names no airline.
- Google Flights, two real searches on 2026-12-16 for trips with no Travelpayouts price:
  - Boston to Seattle, one way, 1 adult: 19 flights in 3.9 s, from 239 USD.
  - Chicago to Miami, round trip, 2 adults: 17 flights in 48.4 s, from 316 USD. This is the price of
    both travellers and both ways, so the page says "in total". The agent waits 60 s at most.
  - The answer's `requestMetadata.url` opened the same trip with the same prices in a browser. It is
    one link for the search; a link for one flight needs a `bookingToken` (15 more credits).
- Google Flights takes airport codes, not city codes ("NYC"). `places2` with `types[]=airport` gives
  the airports of a city. The agent leaves out those with weight 1 (Van Nuys), and uses the city code
  when the lookup gives none (San Francisco).
- A Google airline can have a name that SGD does not list ("Frontier"). After the user chooses such
  a flight, the next search does not filter on that name.
- There is no cache: the same search made again costs 15 credits again.
- A flight shows its airports, because a "New York to Los Angeles" price can be for Newark to Santa
  Ana (EWR to SNA). All 175 rows of our check had both airports and the stops of the way back. The
  airports are those of the way out; the API does not name those of the way back (2026-12-16).
- These facts were not in any document and were checked only by hand or not at all:
  - The Aviasales one-way search path: opened in a browser on 2026-12-15, it read New York to
    Chicago on 5 March for 1 adult. The round-trip form comes from the docs' `link` example;
    the links in real answers have the same form (2026-12-16).
  - Booking.com search parameters (`ss`, `checkin`, `checkout`, `no_rooms`): opened in a
    browser on 2026-12-15, it read the place, both dates and the rooms.
  - `autocomplete.travelpayouts.com/places2` and `api.travelpayouts.com/data/en/airlines.json`
    are not in the API docs. They answered without a token.
  - The HasData response shape came from its product page, not the API reference. Real searches on
    2026-12-16 (San Diego, 3 nights) had this shape, in 3 to 11 s. The star and wifi filters
    worked: all 18 hotels had 4 stars and wifi. A property that does not parse is skipped, so a
    changed shape gives the search link.
- Google Hotels also returns vacation rentals (5 of 20 in the first search). The agent leaves them
  out, because the user asks for a hotel.
- Not done: the Travelpayouts partner marker (its link format is not documented where we
  could read it), the `market` parameter (left at its default), refundable fares, and the seat
  class and passenger count in the Travelpayouts search (its prices are for 1 adult).
- The SYSTEM prompt now says that a booking tool shows a confirmation or a link. Gemma's tool
  choices on the SGD planner bench were not measured again; the rules planner bench is
  unchanged.
- `make dev` starts both apps. The console no longer proxies `/v1/agent`.

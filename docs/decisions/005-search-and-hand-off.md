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
- Hotels: HasData Google Hotels API. The free plan has 1,000 credits a month; a search costs
  10. Each property has a `link` to the hotel or the site that lists it.
- No key, or no result: one search link on Aviasales or Booking.com with the user's place and
  dates, and no options.

**A separate app.** BookingDesk moves from `web/` to `desk/` (port 5174) with its own design:
a seat by the window. One sky picture fills the first screen, then closes to the trip panel, which
shows the details the agent has read and the ones it still needs. Sign yellow is only on the
buttons that leave for a booking site. Each option is a ticket whose stub holds its action. (The
first version, airport wayfinding in Overpass, also had a yellow page header, so yellow marked
nothing.) The sky (`desk/src/assets/sky.webp`) was rendered for this project: no licence applies.

## Alternatives considered

### Book through a supplier API
- Pros: the user stays in BookingDesk.
- Cons: payment, refunds and a contract with each supplier.
- Rejected: out of scope for a demo of structured extraction.

### SerpApi for flights and hotels
- Pros: one API for both, with Google Flights and Google Hotels data.
- Rejected: its sign-up needs a phone check that was not available for this project.

### Keep BookingDesk as a page of the SchemaGate console
- Rejected: the console is a developer tool for the gateway; BookingDesk is a product for
  travellers. One page cannot have both designs.

## Consequences
- Flight prices are cached: Travelpayouts returns prices that its users found in the last
  48 hours. A route nobody searched has no price, and the agent then gives the search link.
- These facts were not in any document and were checked only by hand or not at all:
  - The Aviasales one-way search path: opened in a browser on 2026-12-15, it read New York to
    Chicago on 5 March for 1 adult. The round-trip form comes from the docs' `link` example.
  - Booking.com search parameters (`ss`, `checkin`, `checkout`, `no_rooms`): opened in a
    browser on 2026-12-15, it read the place, both dates and the rooms.
  - `autocomplete.travelpayouts.com/places2` and `api.travelpayouts.com/data/en/airlines.json`
    are not in the API docs. They answered without a token.
  - The HasData response shape comes from its product page, not the API reference. A
    property that does not parse is skipped, so a changed shape gives the search link.
- Not done: the Travelpayouts partner marker (its link format is not documented where we
  could read it), the `market` parameter (left at its default), seat class and refundable
  fares, and the passenger count in the live search.
- The SYSTEM prompt now says that a booking tool shows a confirmation or a link. Gemma's tool
  choices on the SGD planner bench were not measured again; the rules planner bench is
  unchanged.
- `make dev` starts both apps. The console no longer proxies `/v1/agent`.

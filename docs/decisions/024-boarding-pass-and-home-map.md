# ADR-024: A flight is a boarding pass, and the map opens on India

## Status
Accepted. Refines [ADR-006](006-two-tone-desk.md) and [ADR-007](007-trip-on-a-map.md). Two tones,
one solid key, the map and the conversation stay.

## Date
2026-12-26

## Context
The user asked for refinements, with the gallery httpster.net as the source of ideas. We listed its
3,160 entries and looked at the preview pictures of all 55 travel sites and of the newest sites in each
of its 48 types and styles. We took decisions from them, not text, pictures or brands.

On our page, a flight was five small lines. The first map showed mostly America, but the app finds
trips in India. The examples did not look like keys. The text under the ticket was one long run.

## Decision
| Change | Why | Seen in |
|---|---|---|
| The airports of a flight are large. The line between them has a dot for each stop of the way out | The eye finds the way and the stops first | Flight Card |
| The times stand in two columns, "Out" and "Return" | "05:35 / 11:45" did not say which is which | Flight Card |
| Two round cuts at each tear line of the ticket | Each part is bought apart | Consider |
| Examples and trips are rows over the full width, with rules | They look like keys. Hover adds a line, a press swaps the tones | Uncut, Farago Projects |
| Parts that open have a rule, a plus and a minus | The page shows what is open | Uncut |
| Tips have the title "Good to know" | A title for each group | Lorenzo Dal Dosso |
| The map opens on India | It shows where the app works, and the first flight of the map is short | Our own check |

The page does not name the airports of the way back: the source does not give them. Unknown stops
say "Stops: see site".

## Alternatives considered

### Photos of places, as most travel sites in the gallery have
- Rejected: the app has no photo of the hotel that it offers, so a photo would promise something else.

### A form with city and date boxes on the first page (Augarten, Vossy)
- Rejected: the user asks in their own words. The details become controls after the first message.

## Consequences
- The borders of India fill the first screen. Disputed borders are left out (ADR-007). Check the rules
  for maps of India before the page is public.
- Checked in Chromium from 320 to 1440 px, with long names and prices in lakhs. Not checked on a real
  phone or in Safari.

# ADR-030: The user sets the size of the panel

## Status
Accepted. Changes the heights of the panel in [ADR-007](007-trip-on-a-map.md).

## Date
2026-12-29

## Context
On a phone of 390 x 664 px the conversation had 208 px, 31% of the screen. The name, the trip and the
message box took the rest of the panel, so a plan showed no flight without a scroll. The owner asked for
more room, and for a panel that the user can resize on a phone and on a desktop.

## Decision
**More room from the start.** On a phone a trip has 88% of the height (it was 75%), and the first screen
75% (it was 66%). The conversation has 283 px on the same phone. The map keeps a strip of about 80 px.

**A grip on the free edge** (`desk/src/Grip.tsx`): the top on a phone, for the height, and the right side on
a desktop, for the width. On a desktop the panel already has the full height.
- The panel follows the finger and stays where the user leaves it.
- A press with no drag gives the largest size, then the size of the design. So nobody has to drag.
- The arrow keys and Enter do the same. For a screen reader it is a separator with a value.

**The browser keeps the size** (local storage), so it is there on the next visit. The Privacy page says so.

**Limits.** On a phone from 24 rem to the full screen. On a desktop from 24 rem to 60% of the width: the map
needs 30%, or it draws the trip above the panel. In a low panel the trip scrolls, and at least 80 px of conversation
and the message box stay in view.

**Names beside the dots** in a strip of map under 160 px: over and under them there is no room.

## Alternatives considered
- **A drawer library (Base UI, Vaul):** made for a sheet that closes. This one never closes, and has no
  library of components. About 130 lines do it.
- **Fixed steps (low, middle, full):** the user asked for a free size.
- **Also the height on a desktop:** a lower panel shows less text and gives the map nothing, because the map
  stands beside it.

## Consequences
- One size for all pages of the app, and one for each browser, not for each account.
- Checked in Chromium from 320 to 1280 px, with touch events: 60 frames a second in a drag on a Mac. Not
  checked on a real phone or in Safari.

# ADR-007: The trip is the picture: BookingDesk on a map

## Status
Accepted. Replaces the layout and the colours of [ADR-006](006-two-tone-desk.md). Its rule of one
solid key, the radio list and "no opacity" stay.

## Date
2026-12-16

## Context
The panel of ADR-006 was clear but plain. A wait of 2 to 20 seconds for the local model showed one
line of text. The design needed a picture that means something, not a decoration.

## Decision
**A map fills the screen.** It shows the cities of the request. On a desktop the panel stands beside
the map; below 1024 px it is a sheet under the map.

**Two tones.** Blue `#1D2FD0` is the sea and the panel. White is the land, the text and the keys. Red
`#B3261E` is only for the dot and the title of an error, on a white block.

**Motion follows the agent** (`desk/src/map/atlas.ts`):
1. The agent reads the details: the view flies there (van Wijk and Nuij's zoom), the first dot
   lands, the line leaves it, the second dot lands.
2. The agent searches: a plane flies along the line. For one city, rings go out from it.
3. The reply comes: the plane lands, and the rows wipe in.

Motion is movement, drawing and wipes. A fade would make a third tone. With "reduce motion" on, the
map jumps to each end state. Nothing is drawn while nothing moves: the local model needs the GPU.

**The app finds the cities itself**, in `desk/src/map/cities.json`. The agent and its API do not change.

**A press on a detail** starts a message that changes it ("Leave on ").

## Alternatives considered

### Ask the agent for the positions
- Cons: `places2` is not documented, and we could not confirm that it returns positions. It also
  answers only when the search runs, so the map would be late.
- Rejected.

### A map library with tiles (MapLibre, Leaflet)
- Pros: streets, and the user can move the map.
- Cons: a large dependency, a tile service, and tiles in other colours.
- Rejected: two canvases and about 400 lines do what this page needs.

### SVG in place of canvas
- Rejected: the browser would draw about 100,000 points again for each frame of a zoom.

## Consequences
- The map data is 1.6 MB (0.6 MB with gzip). It loads after the page; the panel works without it.
- `node scripts/build-map.mjs` makes the data from Natural Earth (public domain) and GeoNames
  (CC BY 4.0, named on the first screen). Prettier does not format it.
- Disputed borders are left out, so some borders have a gap. Check the rules of a country before you
  publish the map there.
- A city under 30,000 people (5,000 in the US) is not on the map. The booking still works.
- A shared name means the largest city, unless the user gives a US state. The sample restaurants
  use the city nearest to San Francisco.
- The map is a picture: the user cannot move it.
- Checked in Chromium from 320 to 1440 px, with a fake model and fake prices. Not checked on a real
  phone, in Safari, or for frame rate on the Mac.

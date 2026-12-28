# ADR-006: BookingDesk is one panel in two tones, with one solid key

## Status
Accepted; its layout and colours are replaced by [ADR-007](007-trip-on-a-map.md). Replaces the window design of [ADR-005](005-search-and-hand-off.md). Its other decisions stay. Icons are back,
next to words: [ADR-025](025-icons-next-to-words.md).

## Date
2026-12-16

## Context
The window design had a sky picture, a ticket for each option, icons, an opening transition and
a yellow for the buttons that leave for a booking site. Many parts asked for attention at the
same time, and the next action was not always clear. The agent and its API were not the problem.

## Decision
**Two tones.** Light `#E6E8E5` is every surface. Dark `#1D1E1C` is all text, lines and keys. Red
`#B3261E` is only for the dot and the title of an error. Tailwind's own colours and text sizes are
removed from the theme, so a class such as `bg-white` makes no CSS. Opacity is not permitted: it
makes a third tone. `desk/src/tokens.test.ts` fails on any other hex colour or on opacity.

**One solid key.** At most one key is solid: the next action. `solidKey` in `desk/src/ui.tsx`
selects it, by the first rule that applies:
1. The agent works: none.
2. The user typed a message: "Send".
3. A booking waits: "Confirm booking".
4. A results list or a search link is open: "Open on ..." or "Choose".
5. The agent asked a question: none. The answers are equal.
6. Otherwise: "Send".

"Send" is never disabled. With an empty box it moves the cursor there.

**Results are a radio list.** Each row is a native radio input, so the arrow keys work with no code.
The cheapest row is selected first; on a tie, or with no price, the first row. One key acts on the
selected row.

**The request is always in view.** On a desktop it is a column with a dot for each detail: filled
when known, hollow when missing. Below 1024 px it is one line that opens.

**Removed:** the sky picture, the tickets, the icons, the opening transition, the "Lowest of these"
mark, the list of sample bookings, and the chips that chose from an old results list.

## Alternatives considered

### Keep the window design
- Pros: it is easy to remember.
- Cons: an image to load, and special error handling for the opening transition.
- Rejected: the decoration did not help the user to book.

### One button in each row
- Pros: one click less to open a row that is not the cheapest.
- Cons: three or more equal buttons, so no clear next action.
- Rejected: it breaks the rule of one solid key.

### Grey for secondary text
- Pros: an easy way to show rank.
- Cons: a third tone, with less contrast.
- Rejected: size and weight show rank.

## Consequences
- To open a row that is not preselected takes one more click.
- The browser draws the calendar popup, so it can show other colours.
- There is no dark mode.
- A key fades only while it is pressed. A fade from solid to outline showed grey for 120 ms.
- The colour test reads the source, not the screen. Tailwind's own base CSS still holds a few other
  colour values that draw nothing here.
- Checked in Chromium at 320, 390, 768, 1024 and 1440 px, with emulation only. Not checked on a real
  phone.

## Update, 2026-12-26: Ink navy
The bright blue of ADR-007 was too strong on a full-screen map. The two tones are now Ink navy
`#1B2A52` and a softer white `#F4F6FA`. Red `#B3261E` stays, for errors only. There is no yellow.

Contrast of text rises from 8.9 to 12.9. Red on the new white has 6.0. The usual minimum is 4.5.
Met, Not met and Not checked use words and dots, not new colours. Not met is not an error, so it is
not red.

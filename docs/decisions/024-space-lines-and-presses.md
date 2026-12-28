# ADR-024: Space, lines and presses have roles

## Status
Accepted. Extends [ADR-006](006-two-tone-desk.md) (two tones, one solid key) and
[ADR-007](007-trip-on-a-map.md) (the panel over the map). It is about the page in `desk/`, not about the
console in `web/`.

## Date
2026-12-28

## Context
Colour and type had rules and a test. Space, borders and corners had none. An audit of `desk/src` found:

- **Distances:** 10 different steps. On a phone, the content of the first screen began at 8, 16, 20 and
  24 px. The message box stood 4 px outside the column of the text above it.
- **Lines:** the same hover drew 1 px on one key and 2 px on the next. Text that you can press had a line
  of 1 px or 2 px. The "Open on" key had two border colours, and the wrong one won: it was 2 px too
  small on each side.
- **Presses with no sign:** the examples and "Your trips" looked like bold text. Only a mouse over them
  showed that they are keys, and a phone has no mouse.
- **Errors:** four designs, one of them plain text.
- **Labels:** "Email" stood nearer to the paragraph above it than to its own field.
- **Header:** written four times, and 4 px lower on a page with little text.

Two books gave the direction. *The Design of Everyday Things* (D. Norman): a thing must show what you can
do with it, and what it did. *Don't Make Me Think* (S. Krug): the user must not have to ask "can I press
this?".

## Decision
**Space says what belongs together.** The distances have the name of their role (`desk/src/index.css`):

| Role | Size | Between |
|---|---|---|
| `line` | 4 px | the lines of one thing |
| `near` | 8 px | one thing and its pair: a label and its field, a dot and its word, two keys |
| `part` | 16 px | the parts of one block, and the inside of a block, a key and a field |
| `apart` | 24 px | one block and the next |
| `edge` | 20 px, 24 px on a desktop | the edge of the panel and everything in it |

Nothing stands outside the edge, except a list that scrolls sideways and the bar of a sticky key.

**One line: 2 px.** A line does one of three things: it goes around what you can press or fill in, it goes
under words that you can press, or it marks an edge where text goes out of view.

**A press looks the same everywhere:**

| State | Sign |
|---|---|
| You can press it | a line around it or under its words |
| The mouse is on it | the line is double |
| The keyboard is on it | a ring of 3 px, 2 px away |
| It is pressed | the two tones change places |
| It is chosen | white |
| It is not available | the line is dashed, and nothing else is dashed |

Everything that you press or fill in is 48 px high or more (`key`).

**Corners say what a thing is:** `key` 12 px, `block` 16 px, `panel` 24 px.

**Shared parts** (`desk/src/ui.tsx`): `Panel`, `Alert`, `SOLID`, `OUTLINE`, `ON_WHITE`, `TEXT_KEY`, `LINK`,
`ROW`, `FIELD`, `BLOCK`, and `Fold`, `Icon` and `Mark` ([ADR-025](025-icons-next-to-words.md)). Use one of them before you write a class.

`desk/src/tokens.test.ts` fails on any other distance, line, corner or height. The browser test measures
the left edge and the dots.

## Alternatives considered

### Keep the numbers of Tailwind, with a list of permitted ones
- Pros: no new names.
- Cons: `p-4` says a size, not a reason, so the next person must guess which one fits.
- Rejected.

### Rows without a box, with an arrow
- Pros: lighter, the usual look of a phone list.
- Cons: a new icon, and a second sign for "you can press this".
- Rejected: a box is already the sign of a key.

## Consequences
- The first screen on a phone shows two examples and the top of the third. It showed three.
- A token must not have the name of a CSS word. `--spacing-block` made `inline-block` a width, and the
  dots became bars. The role is `apart` for this reason.
- The tests read the classes, not the screen, so look at a changed screen at 320, 390 and 1440 px.
- Checked in Chromium only, at 320, 390, 720 and 1440 px, with long names, Hindi text, 12 trips and
  nine travellers. Not checked on a real phone or in Safari.

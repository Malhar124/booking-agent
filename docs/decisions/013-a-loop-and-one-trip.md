# ADR-013: A search that fails is tried again, and the topics share one trip

## Status
Accepted. Replaces "one message, one step" of ADR-003.

## Date
2026-12-16

## Context
Each message ran one step. A search with no result ended the turn, and the user had to find out which
wish was too much. "Is there a cheaper one?" changed no value, so it got no answer. A hotel after a
flight asked for the city and the date again, although the user had said both.

## Decision
**A loop with limits in code.** When a search finds nothing, the agent searches again with one wish
less, then without all of them. A flight can also move to the days near the date. At most 4 searches
run in one turn, and at most 2 when they cost credits (hotels). The answer says what changed:
"Nothing fits all your wishes. I searched without the price limit." The cheapest options then come
first, because a low price was the wish. The loop can only search. A booking still needs the Confirm
button or a typed "yes" (ADR-012).

**The local model picks the wish that goes first,** from a closed list, because only the user's words
tell it: in "under $200, I do not mind the day", the day can go. When the model fails, the rules have
an order of their own.

**A lower price on request.** "Is there a cheaper one?" searches below the lowest price on the
screen, for a flight also on near days. With no result, the old options stay and the answer says so.

**One trip.** Flight, hotel and restaurant share the place, the dates, the people and one budget. A
topic borrows a value only when the user did not give it for that topic. Nothing is copied: the value
is read at each use, so a changed flight date also moves the hotel. The answer names what it took:
"From your trip: San Francisco." The budget of the trip limits the flight, and what is left limits
each night of the hotel.

**The topic from its own words.** A message that has a word for exactly one topic ("hotel", "fly",
"table") needs no model call for the route.

## Measurements
Which wish goes first, 12 made-up messages with one correct answer each:

| Picked by | Correct |
|---|---|
| Fixed order of the rules | 6 |
| Qwen2.5-3B | 6 |
| granite-4.1-3b | 7 |
| Qwen3-4B | 10 (1.3 to 1.7 s) |

Topic words on 12,485 SGD turns: 4,205 turns have a word for exactly one topic, and 3 of these are
wrong. They find 1,458 of the 1,610 first or changed topics.

The effect on full conversations is in ADR-012.

## Alternatives considered
- **The model picks each step freely.** The steps are few and known, and a wrong step costs a paid
  search. The model decides only what code cannot know.
- **Ask the user which wish can go.** One more message for each empty search. The answer names the
  changed wish, so the user can still correct it.
- **Copy the values of the trip into each topic.** A later change would leave old copies behind.

## Consequences
- A hotel search that finds nothing can cost 20 credits in place of 10. The daily limit of paid
  searches (`HASDATA_DAILY_CREDITS`) covers both.
- The order is fixed and the list of wishes is closed. This is a search with a few retries, not a
  planner that invents steps.
- The words for the topics are English and belong to three services.

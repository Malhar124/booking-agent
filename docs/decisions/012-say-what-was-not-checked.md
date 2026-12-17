# ADR-012: Each wish is met or named, and full conversations are the test

## Status
Accepted. Changes ADR-003: a typed "yes" now books.

## Date
2026-12-16

## Context
The benches of ADR-003 and ADR-004 test one step at a time, with the correct input for that step.
They gave 98.5%, and they did not show these faults:

- "A hotel with a pool under $90" lost both wishes. The agent showed three hotels and did not say so.
- "yes" after "Please confirm." did not book. "No" to a question, and "not Delta", changed nothing.
- A wish could not be taken back.

## Decision
**Each wish is met, or the answer names it.** A price limit, a limit on stops, an airline to avoid and
an amenity of a hotel filter the options. What no source can check is in the answer: "I could not
check: with a terrace."

**Code reads the wishes that have no field,** with a list of phrases ("with a ...", "near the ...",
"quiet"). The local models lost them: asked for as one more slot, they found 1 or 2 of 8, and asked
for as a field of its own, 7 of 8 with false wishes or lost values. The phrases found 9 of 9 with no
false one in the same test. Those messages were known when the phrases were written, so a wish in
other words can still be lost.

**A typed "yes" books, and "no" cancels,** but only while a booking waits, and only when the message
has no other word that could be a change. "Yes, but at 8" is a change, and it asks for a confirmation
again. Until now only the button booked.

**Full conversations are the test.** `bench/scripts/run_conversations.py` runs 70 conversations with
the real model, grammar, rules and replies. Only the network is made up, so the check knows the truth
about each option. A conversation passes when everything it asked for is true at the end. 35 are for
development. The other 35 were not read while the agent changed, and only their score counts.

## Measurements
Conversations that end right. The "unread" half is the fair number.

| Agent | Local model | Development (35) | Unread (35) |
|---|---|---|---|
| Before this work | Qwen2.5-3B | 12 | 7 |
| Now | Qwen2.5-3B | 30 | 28 |
| Now | granite-4.1-3b, the default (ADR-014) | 34 | 32 |

`bench/results/conversations.json` has the last row. It took 8.6 s for a conversation, with 146 model
calls for 70 conversations.

Word rules on all 12,485 SGD turns:

| Rule | Result |
|---|---|
| "no", "not", "any ... is fine" | loses 1 of 7,894 correct values |
| Values must be in the text | loses 58 of 7,894 correct values |
| Phrases for other wishes | 133 turns (1.1%) have a hit, and in SGD most of them are no real wish |
| A known city in a restaurant message, when the model misses it | correct in 307 of 307 |
| The only day in a hotel or restaurant message, when the model misses it | correct in 132 of 132 |

## Alternatives considered
- **Hide what was not checked.** The user finds out at the hotel.
- **A language model grades the conversations.** It can be wrong, and it costs calls. The made-up
  network knows the truth, so a plain comparison is enough.

## Consequences
- The same author wrote the conversations and the agent. 70 short conversations in clean English are
  a small test, and real users will get worse results than these numbers.
- The file with the results names the unread conversations that fail. Who reads it to improve the
  agent needs new conversations for the next fair number.
- A false wish gives an odd line ("I could not check: with my girlfriend"), not a wrong search.

# ADR-032: The plan names the words that no rule reads

## Status
Accepted. Adds to ADR-017: rules read a message.

## Date
2026-12-30

## Context
Rules read each message. Words that no rule knows were lost, and the user did not see it. Of 18 new
messages in the style of real users, 16 had such words: "wheelchair assistance needed for my
father", "no stairs please", "Monday morning". A day to come back with no month was also lost
("January 18th, back on the 21st"), so a flight was one way.

## Decision
**The reader removes all that a rule knows, and keeps the rest.** The rest is a list of phrases. A phrase
of small talk only ("can you please plan a trip") goes away. The list of these words is `SMALL_TALK` in
`agent/words.py`.

**A phrase becomes a wish in quotes**, in the words of the user. "Why this plan" shows it as
"Not checked", and the text of the answer has it after "I could not check". The user can change or remove it with the other wishes. The page,
the API and the database did not change.

**Nothing proves words in quotes.** A wish counts as met when the hotel has an amenity with one of its
words. For "my son is afraid of the beach" that is wrong.

**No new search for words only.** When the trip is complete and a message has nothing that a rule reads,
the agent says that it found nothing new to search.

**A day to come back with no month counts from the day to leave.** With no day to leave, the agent asks
for it.

## Alternatives
- **A model that reads the message:** it can use more of these words. It costs time for each message, and
  a hosted model sees what the user writes (ADR-014). It is still possible later: the words are kept now.
- **A new field in the trip:** cleaner than quotes, but the page, the API and the saved trips must change
  for the same text on the screen.

## Consequences
- The plan can name words that do not matter ("long weekend"). That is better than silence.
- A word in `SMALL_TALK` is still lost. "Cheap" is there, because each plan looks for a low price.
- The 117 messages of the benchmark give one phrase with no use, and all 421 tests of the goals pass.

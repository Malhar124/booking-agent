# ADR-017: 50 goals, and a fixed script that the planning agent must beat

## Status
Accepted.

## Date
2026-12-17

## Context
The plan is an agent that gets a goal ("Delhi to Goa, 2 people, 3 nights in January, under ₹40,000")
and finds a whole trip. Without a test we cannot know if a model that plans is better than rules. The
70 conversations (ADR-012) do not answer this: they check one search at a time, in dollars.

## Decision
**50 goals on recorded prices** (`bench/goals/`). 35 are for development and 15 are hidden until the
end of a phase. Code decides if an answer is right, from the truth of the recorded world: the trip,
each limit, the total, the link, and whether a limit that is not met is named. A test proves that each
goal has a plan in this world, and that the 5 impossible ones have none.

**What is recorded, and what is made up.** The free flight prices of 15 pairs of cities (January to
March 2027) and one hotel answer for Goa are real. A Google Flights search costs credits, so that
source is made up from the recorded prices. The hotels of the other cities are made up too.

**Each goal in two wordings.** One author wrote the goals and the rules that read them. So
gemini-3.5-flash wrote each made-up goal again, as a person in India types it, and each line was
compared by hand. This is not a small detail: the first rules read 35 of 35 development goals in the
author's words and 17 of 35 in the other words.

**Two baselines.** The current app, and `agent/script.py`: scan the free prices for the cheapest day,
find a hotel for the rest of the budget, and calculate the total. When nothing fits, it gives the
nearest plan, the limit that it does not meet, and the difference. No model decides a step. A run
costs at most 45 credits. The script is also the fallback for a planner that does not answer.

**Rules read the goal for the script** (`agent/trip.py`). With one schema for the whole trip, the local
model gave no field of the trip for 25 of the 36 development messages that have one, at 2 to 4 s each. The app is for India
only, so the table of cities knows the names.

**One free call for a month** (`Travel.scan_dates`). It gives the lowest recent price of each day. A
round trip is then two single tickets, and the answer says so: the free source has a return price for
few pairs of days.

## Measurements
`uv run python bench/scripts/run_goals.py`, no network, granite-4.1-3b for the app.

| Goals reached | Current app | Fixed script |
|---|---|---|
| Development, author's words | 17 of 35 | 35 of 35 |
| Development, other words | 12 of 35 | 32 of 35 |
| Hidden, author's words | 5 of 15 | 15 of 15 |
| Hidden, other words | 3 of 15 | 15 of 15 |
| A flight and a hotel with a budget | 0 of 24 | 23 of 24 |
| Flexible dates | 0 of 12 | 12 of 12 |
| Correct "no plan fits" | 3 of 10 | 10 of 10 |
| Limits broken and not named | 6 | 1 |
| Invented prices, dates or links | 0 | 0 |
| Seconds, median | 8.2 | under 0.1 |
| Credits, most and mean | 20 and 5.3 | 25 and 10.8 |

The test favours the app where there was a choice: the simulated user asks for the part that is
missing ("Now the hotel"), and the best of its options counts. The times have no network in them.

The script misses three, all in the other words: "price limit hata do" (remove the price limit), "air
india express chor ke" (except Air India Express) and "delhi exit" (from Delhi).

## Consequences
- **The script already meets the targets of the plan,** except for one limit that it does not name. So
  these goals cannot show that a planner is better. The plan says: if the script wins, ship the script.
- **The numbers of the script are too kind.** The hidden goals have the same author as the rules, and
  the rules were corrected on the other words of the development goals. A second writer is a model, not
  a user.
- New targets for the planner: at least 97 of these 100, no limit broken without a word, and better
  than the script on new goals that the script cannot do by design: a choice between wishes ("a little
  more money is fine for a hotel at the beach"), conditions, two cities, and messages that real people
  write. Those goals come before the loop.
- The loop must also beat the script when the same model reads the goal for both. Otherwise the test
  measures the reading, not the planning.
- A new recording changes the prices and can make a goal impossible. The test then names the goal.
- The current app does not use the script, the trip or the scan yet.

## Alternatives considered
- **YAML files for the goals:** rejected. The conversations are Python data, and YAML needs a
  dependency.
- **Record real Google Flights answers:** rejected. 15 credits for each route and day.
- **Only the author's wording:** rejected, see the numbers above.

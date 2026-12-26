# ADR-021: Code compares whole plans and chooses three

## Status
Accepted.

## Date
2026-12-26

## Context
Phase D of `next.md`. Until now the script took the cheapest day, then the best rated hotel that the
rest of the budget allowed. It never compared a flight and a hotel together, and it gave one plan.

## Decision
**`agent/solver.py` is pure code.** It gets the offers of a run and pairs each flight with each hotel
of the same days. It removes the pairs that break a limit. The score of a pair is its total in rupees
plus what each lack is worth: 1,000 for each stop and traveller, 1,000 for each rating point below 5,
and 3,000 for a wish that is not confirmed, both for each room and night. The lowest score wins.

**Three plans: best overall, cheapest, fastest.** A plan that wins twice has both labels, and the next
one says "next". There is no "fastest" plan when the travel time of a plan is not known.

**The days for the paid hotel searches** are those of the best, the cheapest and the fastest flight.
They do not depend on the user's costs. So a slider on the page changes the plan, and starts no new
paid search while the prices are fresh. The day with the cheapest flight is searched first. When no
hotel fits its budget, the other days are not searched.

**When nothing fits,** the answer names the cheapest plan that breaks only one limit, for each limit,
and up to 3 nights less. A limit is never relaxed without these words.

**No rule reads the seller or the source.** A test changes both and gets the same order.

## Measurements
- 40 trips on the recorded prices, against a comparison of all pairs with separate code: 22 have a plan
  on the free prices, and the app finds the true best in 22 of 22. In the other 18, it says that
  nothing fits, or it finds a plan with the paid flight search. Each is checked against the raw data.
- The same 22 with a budget equal to the lowest total: 22 of 22. This test found a bug that the 40 trips
  did not: 3 of 22 failed, because the day with the best score was searched first.
- The same 22 with a stop worth 0, 3,000 and 6,000: the true best each time, with no new credits.
- The 50 goals stay at 97 of 100. The most credits in one goal: 30.

## Limits
- "True best" is for the recorded prices, where a hotel has the same price on each day. With real
  prices, a day that was not searched can be better.
- The costs are guesses. The cost of a wish went from 2,000 a stay to 3,000 a night after goals with a
  beach or a pool failed. One of them (hotel-07) is in the held-out set, so that set is no longer a clean
  test of this value.
- Not built: a live flight search for the chosen plan (15 credits a run), as `next.md` wants. The paid
  search runs only when the free prices give no plan. The flight price can be up to 48 hours old, and
  the page says so.
- "Morning flight" is still a hard limit and not a cost.
- Paid flight answers give no travel time to the solver, so their plans have no "fastest" label. The
  recorded prices have no travel time either: "fastest" is tested only on made-up offers.
- The lines with one change and the lines on what would fit are written by code from the same totals.
  The audit does not read them.

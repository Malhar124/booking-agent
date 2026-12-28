# ADR-020: Each fact has a source, and code audits the text of a plan

## Status
Accepted.

## Date
2026-12-26

## Context
Phase B of `next.md`: no wrong number on the page, and each price with its source and its age. A real
hotel search and a real Google Flights search (Delhi to Goa, February 2027, 25 credits) showed what
the sources say:

- Hotels: all 20 had only a price before taxes. 3 of 20 named the seller. The 9 advertisements were in
  a list of their own, with a seller each. No answer had an expiry time.
- Google Flights: no seller and no expiry time.
- Aviasales (free): it names the seller. The day on which the price was found is only in the link,
  which is not documented. There is no expiry time.

## Decision
**`agent/ledger.py`: one row for each fact of each offer** (price, time, stops, rating, link), with
the source, the seller, and when it was read. The rows are saved in the transaction that saves the
step, before the page gets it. A deleted or old trip takes its rows with it.

**A price counts as fresh for 30 minutes after it was read.** `next.md` wanted the expiry time of the
free prices, but they have none. 30 minutes is also how long a paid answer is used again.

**`agent/audit.py` reads the finished text of a plan.** Each amount, date, time, number and name must
be a fact, a word of the user, or a value that code calculates again. Each wish that is not met or not
checked must be stated.

**No model writes the text of a plan today.** The template is the only writer, so a refusal has no
safer text to show: the app logs `audit_refused` and shows the template. When a model writes, it gets
two tries, then the template.

**The page** shows the source and the time under each price, "Why this plan" (wishes, calculation,
sources), and "Check again" when a price is older than 30 minutes.

**Changed on 2026-12-28: a sentence that fails is not shown.** `clean` reads each sentence of the
page: the lead, the news of a live price, the notes, "What would fit", "With one change", the tips,
and the same parts of the other plans. The proof is the plan itself and one other offer of this
search at most, because true facts of two hotels can make a false sentence. A lead that fails becomes
"This plan does not meet each of your limits.", so a broken limit is never hidden. A total that is
not the sum of its lines goes, with its lines. The log has the place of the sentence, not its words.

## Measurements
- 30 of 30 planted errors caught: 10 kinds, each in 3 replies.
- 0 true replies refused, for the 100 texts of the 50 goals.
- For the sentences of the page: each planted error is hidden, and no true sentence of the 100 goals
  is. The check takes 10 ms at most.
- The script stays at 97 of 100 goals, with 0 invented facts.

## Limits
- The labels ("Cheapest"), the table of wishes and the text about other sellers are not read again.
- The planted errors and the audit have the same author. Errors of a real model can be different.
- The audit does not find a true amount in the wrong place, or a number in words.
- It cannot see that the app read the user's words wrongly. That is the one limit in the goals that is
  broken and not said.
- The seller of a hotel is not read yet: phase E.

# ADR-033: A part of the day is a limit on the day to leave

## Status
Accepted. Adds to ADR-021 ("morning flight" is a hard limit) and ADR-032.

## Date
2026-12-30

## Context
"Morning flight" was a limit, but "Monday morning" and "tomorrow evening" were not. The plan only named
them as not checked. Also, a change of mind kept the old time: "a morning flight", then "make it an
evening flight", asked for a flight before 12:00 and after 17:00. No flight can do that.

## Decision
**A part of the day next to the day to leave limits the flight.** Morning is before 12:00, afternoon is
12:00 to 17:00, evening is after 17:00, night is after 20:00. "Tonight" is this evening.

**Next to another day it limits nothing.** In "Sunday evening, I have a meeting Monday morning" the
flight leaves on Sunday evening. The plan names "Monday morning" as not checked. The same is true for the
way back, for an arrival, and for a trip with only a hotel: no source checks these times.

**Two parts of the same day limit nothing** ("Monday morning or Monday evening"). Two limits cannot say
that, so the plan names both as not checked.

**A new time takes the place of an old one when no flight can have both.** Else both stay: "a morning
flight", then "leave after 9 am", is 9:00 to 12:00.

## Consequences
- A plan can now have no flight where it had one before, because a time to leave is a hard limit.
- The day to leave is still the first day in a message. "Meeting on Monday morning, fly Sunday evening"
  looks for a flight on Monday.
- "At 7 pm" with no "after" or "before", and the Hindi "subah" and "shaam", stay words in quotes.

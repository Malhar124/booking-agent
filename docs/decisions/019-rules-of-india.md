# ADR-019: The rules of India are data files, and the total has the hotel tax

## Status
Accepted.

## Date
2026-12-26

## Context
Google Hotels gives a price before taxes for India. The app compared that price with the budget and
said "before taxes", so a plan could look cheaper than it is. Holidays, train booking dates and
cities with two airports were not known to the app.

## Decision
**Data in `agent/data/india/`, rules in `agent/india.py`.** Each file has its sources and the day of
the check. A new tax rate is a new item with its first day, and needs no code.

**The total and the budget have the hotel tax.** Code adds it only when the source says "before
taxes" and the city is in India. The text says "with about", because it is an estimate. When the
source does not say it, the plan shows "the hotel tax in the price: Not checked" and adds nothing. A
limit for one night stays a limit before taxes, and its wish says so.

**Tips are facts that code can prove:** a holiday on a day of the trip, the long weekend that needs
the least leave (only for a trip with flexible days), and when train booking opens. No tip says that
prices will rise. The train line always says that the train was not checked.

**The airports of a city in India come from the file,** not from the undocumented place service.

## What is not certain
- A room up to 1,000 rupees has 5% tax here. One guide names the notification that ended the
  exemption in 2022. Another page says that such rooms are exempt. The notification was not read.
- The holidays are the 17 of central government offices in Delhi, copied from two pages that agree.
  The government PDF was not read. Four depend on the moon.
- Some day trains open their booking at another time than 60 days before.

## Measurements
The script stays at 97 of 100 goals, with the tax also in the truth of the test.

The free flight source has a price for both ways on a median of 1 of 28 days, for 20 routes in
February 2027 (`bench/results/routes.json`). 7 routes have none. Delhi to Goa has all 28. So the
search over many days works for few routes, and the solver of phase D must say when it had one day.

## Consequences
- The files need a check every 3 months, and a new holiday file each year. With no file for a year,
  the app shows no holiday.
- State holidays are not in the file.
- A place with no airport still uses the nearest one that the table has, with no question.

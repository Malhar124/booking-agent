# ADR-035: Help after the booking: saved flights, the free 48 hours and the price now

## Status
Accepted. The first step from a trip planner to a travel agent.

## Date
2026-12-30

## Context
BookingDesk ended when the user opened the site of a seller. A chat model can also plan a trip, so that part
alone is no reason to use BookingDesk. After the booking, the user is alone with rules that they do not know.

DGCA, the aviation authority of India, has such a rule: Civil Aviation Requirements, Section 3, Series M,
Part II, Revision 3 of 24 February 2026, in force since 26 March 2026. Paragraph 3 (e):

> The airline shall provide "Look-in option" for a period of 48 hours after booking ticket. During this period
> passenger can cancel or amend the ticket without any additional charges, except for the normal prevailing
> fare for the revised flight for which the ticket is sought to be amended. This facility shall not be available
> for a flight whose departure is less than 7 days for domestic flight and 15 days for international flight from
> booking date when ticket is booked directly through airline website.

Paragraph 3 (d) says that the taxes and airport fees come back in each case, also for a ticket that is not
refundable.

## Decision
**The user saves a flight from any seller.** They choose the PDF of the ticket, or paste its text. Rules
read the text (`agent/ticket.py`), and the user checks each field. No model gets it.

**The browser opens the PDF** (`desk/src/pdf.ts`), with pdf.js of Mozilla. The file stays on the device, and the
server never opens a file of a stranger. A worker reads it, with a limit of 20 seconds, 10 MB and 5 pages. The
page loads pdf.js (about 1.7 MB before compression) only when the user chooses a file.

**Little is kept:** the cities, days, times, airline, flight number, price and number of travellers. No name
and no PNR: with both, a stranger can change the booking at the airline. The text is not kept.

**The app says if the 48 hours hold** (`agent/bookings.py`), and it is careful, because wrong advice costs money:

| Ticket | What the app says |
|---|---|
| From the airline itself, 7 days or more before the flight | Free until this day and time |
| From a travel site or an agent | When the 48 hours end, but "do not count on them: ask first" |
| Less than 7 days before the flight, or after the 48 hours | The airline takes its charge; taxes and airport fees come back |

The text of the rule is not clear about tickets of a travel site, and some sellers write 24 hours. With no time of
the booking, the 48 hours count from the start of that day: never later than the real end.

**The price now** is free first (Aviasales, up to 48 hours old). A live check costs 15 credits, only when the user
asks. When a flight costs less, the app gives three steps and does nothing itself. The old ticket goes last, so
the user always has a ticket.

**A calendar file** (RFC 5545) reminds the user of the end of the 48 hours, the check-in and the flight. It needs
no email service, no key and no job on the server.

**The next three flights are on the first screen** (`desk/src/Flights.tsx`), over the examples: the owner saved a
flight and did not find it there. A press opens the bookings. A trip that is over is not shown. The examples wait for
the list, so that no key moves while the user presses it.

## Alternatives
- **Watch the price and send alerts:** needs a job each day, a service for email or WhatsApp, and paid searches
  that nobody asked for. Later, with a decision of the owner. The page says "I do not watch it for you".
- **Read forwarded emails or a mailbox:** needs an address that receives mail, or access to all mail of a user.
- **Only a box to paste text:** the first version. The owner did not know what to paste.
- **Open the PDF on the server:** pypdf has many more known faults, and a bad file would stop the server and not one
  tab.
- **Photos and screenshots:** need a reader for pictures (OCR), as a service or a large package.
- **A model that reads the ticket:** the text has names, a PNR and often a phone number.
- **Sell tickets first:** needs a contract with a supplier and a payment service.

## Consequences
- A new table, `bookings`. The app makes it at the start. On Supabase, run the last block of
  `deploy/supabase.sql` again. A booking goes `KEEP_DAYS` (30) days after its last flight. "Download my data",
  "Delete account" and the backup have it too.
- When DGCA changes the rule, `FREE`, `FREE_DAYS` and the texts in `agent/bookings.py` change, and Help.
- The ticket reader was tested with made-up texts and PDF files, and with one real ticket. The log line `ticket_read` names the fields that it could
  not find, with no value, so that we see which style of ticket is missing.
- The price now is the lowest fare. The user must compare the class and the bags. Of a return ticket only the
  flight out is compared: no source gives the flight back that the user has.
- Not confirmed: an airline may cancel one of two bookings of the same person on the same flight. So step 3 says to
  cancel the old one right after the new one is bought.
- Flights inside India only. To change a saved booking, delete it and add it again.

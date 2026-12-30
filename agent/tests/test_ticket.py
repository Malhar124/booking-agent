"""The reader of a ticket. The texts are made up, in the style of real emails and PDF files."""

import time
from datetime import date

import pytest

from agent.ticket import AIRPORTS, read

TODAY = date(2026, 12, 17)

AIRLINE = """
Dear Ms Test Person,
Thank you for choosing IndiGo. Your booking is confirmed.
PNR/Booking Reference: ABC123
Booked on: 16 Dec 2026, 14:30 hrs
Flight 6E 2341    Mon, 18 Jan 2027
New Delhi (DEL) 07:05  ->  Goa (GOI) 09:40
Boarding closes at 06:40. Web check-in is open.
1 Adult
Base fare  ₹ 5,000
Taxes      ₹ 1,150
Grand Total ₹ 6,150.00
IndiGo, Gurgaon, Haryana
"""
PORTAL = """
From: MakeMyTrip <noreply@example.com>
Date: Thu, 17 Dec 2026 at 09:12
Subject: E-ticket for your trip
Booking ID NF1234567890   Booking date: 17-Dec-2026
Round trip | 2 Adults, 1 Child
DEL → GOI   Air India Express IX-1187
Departure: 18 Jan 2027, 13:20    Arrival: 18 Jan 2027, 15:55
GOI → DEL   Air India Express IX-1188
Departure: 21 Jan 2027, 18:45    Arrival: 21 Jan 2027, 21:20
Total travellers: 3
Total fare: INR 41,500
Convenience fee: INR 899
Amount paid: INR 42,399
"""


def test_a_ticket_of_an_airline():
    assert read(AIRLINE, TODAY).model_dump(exclude_none=True) == {
        "origin": "New Delhi",
        "destination": "Goa",
        "day": date(2027, 1, 18),
        "time": "07:05",
        "airline": "IndiGo",
        "flight": "6E 2341",
        "price": 6150,
        "people": 1,
        "booked_on": date(2026, 12, 16),
        "booked_at": "14:30",
    }


def test_a_return_ticket_of_a_portal():
    assert read(PORTAL, TODAY).model_dump(exclude_none=True) == {
        "origin": "New Delhi",
        "destination": "Goa",
        "day": date(2027, 1, 18),
        "time": "13:20",
        "back": date(2027, 1, 21),
        "airline": "Air India Express",
        "flight": "IX 1187",
        "price": 42399,
        "people": 3,
        "booked_on": date(2026, 12, 17),
        "direct": False,
    }


def test_no_portal_name_is_no_proof_that_the_airline_sold_it():
    """The promise of 48 free hours depends on it, so only the user says it."""
    assert read(AIRLINE, TODAY).direct is None


@pytest.mark.parametrize(
    ("said", "day"),
    [
        ("18 Jan 2027", "2027-01-18"),
        ("18JAN27", "2027-01-18"),
        ("18-Jan-27", "2027-01-18"),
        ("18 Jan '27", "2027-01-18"),
        ("18th January, 2027", "2027-01-18"),
        ("January 18, 2027", "2027-01-18"),
        ("Jan 18", "2027-01-18"),
        ("18 Jan 07:05", "2027-01-18"),  # 07 is no year
        ("18/01/2027", "2027-01-18"),
        ("18.01.2027", "2027-01-18"),
        ("2027-01-18", "2027-01-18"),
        ("31 Feb 2027", None),
        ("18 Jan 2019", None),
        ("you may 10 minutes before", None),
        ("18 Jan 2027 and 25 Jan 2027", None),  # which one?
    ],
)
def test_the_day_of_the_flight(said, day):
    assert str(read(f"Your flight: {said}", TODAY).day) == str(day)


def test_a_flight_that_lands_on_the_next_day_is_no_return():
    text = "Departure: 18 Jan 2027, 23:10. Arrival: 19 Jan 2027, 01:45"
    found = read(text, TODAY)
    assert (str(found.day), found.time, found.back) == ("2027-01-18", "23:10", None)


@pytest.mark.parametrize(
    ("said", "ends"),
    [
        ("Delhi to Goa", ("New Delhi", "Goa")),
        ("Mumbai (BOM) - Bengaluru (BLR)", ("Mumbai", "Bengaluru")),
        ("BOM-NMI", (None, None)),  # two airports of one city
        ("NMI > GOX", ("Mumbai", "Goa")),
        ("DEL T3 07:05 GOI T1 09:40", ("New Delhi", "Goa")),
        ("Pune to Delhi, then Delhi to Leh", (None, None)),  # a change of planes
        ("From: Pune (PNQ)\nTo: Jaipur (JAI)", ("Pune", "Jaipur")),
        ("Delhi to Dubai", (None, None)),
        ("Goa. MakeMyTrip, Gurgaon", (None, None)),
    ],
)
def test_the_route(said, ends):
    found = read(said, TODAY)
    assert (found.origin, found.destination) == ends


@pytest.mark.parametrize(
    ("said", "price"),
    [
        ("Total: Rs. 6,150", 6150),
        ("Total Travellers: 2", None),
        ("Fare ₹1,12,000.50", 112000),
        ("₹5,000 and ₹6,000", None),
        ("Total fare INR 5,000. Grand total (INR): 5,350", 5350),
        ("Total ₹5,000. Total ₹6,000", None),
    ],
)
def test_the_price(said, price):
    assert read(said, TODAY).price == price


def test_a_time_that_is_not_the_departure():
    assert read("Reporting time 05:00. Boarding 06:20. Departs 07:05", TODAY).time == "07:05"
    assert read("Date: 17 Dec 2026 at 09:12. Flight 18 Jan 2027", TODAY).time is None
    assert read("Flight 18 Jan 2027 at 7:05 PM", TODAY).time == "19:05"
    assert read("Flight 18 Jan 2027 at 12:05 am", TODAY).time == "00:05"


def test_it_does_not_give_back_the_pnr_or_a_name():
    """With both, somebody else can open the booking at the airline."""
    said = str(read(AIRLINE, TODAY))
    assert "ABC123" not in said and "Person" not in said


def test_a_table_with_its_titles_in_another_line():
    text = """Date  From  Departs  Flight Number  To  Arrives
18 Jan 27  Pune 22:35 6E 6143  Kolkata 01:15
Terminal 1
Travellers
Total Fare 7,310.00 INR"""
    found = read(text, TODAY)
    assert (str(found.day), found.time, found.price) == ("2027-01-18", "22:35", 7310)
    assert found.people is None  # "1" is the terminal


# --- What pdf.js gives for a PDF: each row of the page is a line (desk/src/pdf.ts) ---------------

SMALL_PRINT = """
1. Check-in closes 60 minutes before departure. Boarding gates close 25 minutes prior to
departure. A charge of Rs. 300 applies per passenger. For flights on or after 1 Jan 2027
bring a photo ID. The airline will return the taxes. Fares are valid until 31 Mar 2027."""
PDFS = {
    # The booking time is in UTC, and the date of the flight is in two lines.
    "indigo": (
        """IndiGo
PNR/ Booking Ref. Status Date of Booking* Payment Status
ABC123 CONFIRMED 16Dec26 20:45:10 (UTC) Complete
IndiGo Passenger - 1/1
Mr Test Person (Adult)
Date From Departs Flight Check-in/Bag drop To Arrives
(Terminal) Number closes (Terminal)
18 Jan Delhi (T1) 07:05 6E 2341 06:05 Goa 09:40
27 (A321) (Dabolim)
Airfare Charges 5,210.00 INR
Total Fare 6,150.00 INR""",
        "New Delhi, Goa, 2027-01-18, 07:05, None, 6E 2341, 6150, 1, 2026-12-17, 02:15",
    ),
    "portal": (
        """MakeMyTrip Booking ID: NF7012345678901
Booked on: Wed, 16 Dec 2026, 02:30 PM
New Delhi → Mumbai XYZ789
Fri, 5 Feb 2027 · Non stop · 2h 15m
AI 2927 DEL 08:00 BOM 10:15
Economy Fri, 5 Feb '27 Fri, 5 Feb '27
TRAVELLER SEAT MEAL
Mr Test One, Adult 12A -
Ms Test Two, Adult 12B -
Base Fare ₹ 9,800
TOTAL ₹ 11,940""",
        "New Delhi, Mumbai, 2027-02-05, 08:00, None, AI 2927, 11940, 2, 2026-12-16, 14:30",
    ),
    # The duration comes before the times.
    "air india": (
        """Booking Reference: QWE456 Date of Issue: 16 DEC 2026
Flight Departure Arrival Duration Class
AI 503 Bengaluru (BLR) Delhi (DEL) 02:50 Economy (U)
Operated by Air India Kempegowda Intl, T2 Indira Gandhi Intl, T3
18 JAN 2027 18 JAN 2027
13:10 16:00
Total Amount INR 7345""",
        "Bengaluru, New Delhi, 2027-01-18, 13:10, None, AI 503, 7345, None, 2026-12-16, None",
    ),
    "both ways": (
        """Trip ID: 261216123456 Booked on 16 Dec 2026
Mumbai to Goa, round trip
Mumbai to Goa Mon, 18 Jan 2027
IndiGo BOM 06:20 1h 15m GOX 07:35
6E-5312 18 Jan 2027 Non-stop 18 Jan 2027
Goa to Mumbai Thu, 21 Jan 2027
IndiGo GOX 19:10 1h 20m BOM 20:30
6E-5313 21 Jan 2027 Non-stop 21 Jan 2027
Travellers: 2 Adults, 1 Child
Total Fare: Rs. 21,480""",
        "Mumbai, Goa, 2027-01-18, 06:20, 2027-01-21, 6E 5312, 21480, 3, 2026-12-16, None",
    ),
    "lands on the next day": (
        """Akasa Air PNR: AKS123
Departure QP 1405 Arrival
2h 05m
22:35 00:40
Pune (PNQ) Kolkata (CCU)
Tue, 9 Mar 2027 Wed, 10 Mar 2027
Booking date: 15/12/2026 09:05
1 Passenger
Total paid ₹5,499""",
        "Pune, Kolkata, 2027-03-09, 22:35, None, QP 1405, 5499, 1, 2026-12-15, 09:05",
    ),
}
PDFS |= {
    "a change of planes": (
        """Date From Departs Flight To Arrives
18 Jan 27 Jaipur 06:10 6E 7131 Delhi (T1) 07:20
18 Jan 27 Delhi (T1) 09:05 6E 2341 Goa 11:40
Total Fare 8,905.00 INR""",
        "Jaipur, Goa, 2027-01-18, 06:10, None, 6E 7131, 8905, None, None, None",
    ),
    "a boarding pass": (
        """From Ahmedabad AMD To Goa GOI
Flight Date Boarding Departure Gate Seat
SG 3712 25 JAN 27 16:10 16:55 4 7F""",
        "Ahmedabad, Goa, 2027-01-25, 16:55, None, SG 3712, None, None, None, None",
    ),
    "both ways, and the first one lands on the next day": (
        """Booked on 16 Dec '26, 10:05 PM
Lucknow → Bengaluru Round Trip
DEPART · Fri, 12 Feb
LKO 2h 40m BLR
21:55 Akasa Air QP-1812 00:35
Sat, 13 Feb
RETURN · Mon, 15 Feb
05:30 Akasa Air QP-1811 08:15
1 Adult
Grand Total ₹13,298""",
        "Lucknow, Bengaluru, 2027-02-12, 21:55, 2027-02-15, QP 1812, 13298, 1, 2026-12-16, 22:05",
    ),
    "an agent": (
        """Airline PNR: 8HJK2L Issued Date: 16-Dec-2026
Flight From To Depart Arrive Baggage
AI-2487 CCU Kolkata GAU Guwahati 02-Feb-2027 02-Feb-2027 15 Kg
Air India Netaji Subhash T2 Lokpriya Gopinath T1 17:40 19:00
Passenger Ticket No. Basic Taxes Total
MR TEST PERSON 098-2412345678 4,100 1,012 5,112
Net Payable: Rs. 5,112/-""",
        "Kolkata, Guwahati, 2027-02-02, 17:40, None, AI 2487, 5112, None, 2026-12-16, None",
    ),
}
KEYS = "origin destination day time back flight price people booked_on booked_at".split()


@pytest.mark.parametrize("small_print", ["", SMALL_PRINT])
@pytest.mark.parametrize(("text", "want"), PDFS.values(), ids=PDFS)
def test_a_pdf_in_a_usual_layout(text, want, small_print):
    found = read(text + small_print, TODAY)
    assert ", ".join(str(getattr(found, k)) for k in KEYS) == want


@pytest.mark.parametrize(
    "more",
    [
        " Bring a photo ID on or after 1 Jan 2027.",  # next to the flight, but a rule
        "\nThank you for your trust." * 20 + "\nWinter sale: 5 Jan 2027",  # no rule, but far away
    ],
)
def test_another_date_in_the_ticket_is_no_flight_day(more):
    assert read(f"6E 2341 DEL - GOI 18 Jan 2027{more}", TODAY).day == date(2027, 1, 18)


def test_a_note_can_say_that_the_booking_time_is_in_utc():
    found = read("Booking date: 16 Dec 2026 20:45\n*Booking Date reflects in UTC", TODAY)
    assert (str(found.booked_on), found.booked_at) == ("2026-12-17", "02:15")
    found = read("Booking date: 16 Dec 2026 20:45\nAll times are local times", TODAY)
    assert (str(found.booked_on), found.booked_at) == ("2026-12-16", "20:45")


# The page of an itinerary, printed in a browser: its header is on each page, and the small print
# has an example with a flight and a day. The style is from a real ticket, all data is made up.
PRINTED = """20/12/26, 9:15 PM
*Date of booking 16 Dec 2026 15:10:44 (UTC)
PNR/Booking Reference ABC123 Confirmed Payment Status Complete
1. Mr Test Person Adult | Male |
Sector Seat 6E Add-ons
LKO-DEL - Standard
DEL-COK - Standard
6E 1201 (A320) {out} Check-in/Bag Drop Closes: 13:20 hrs
Lucknow Travel Time 1h 15m Delhi
LKO - Lucknow Airport DEL - Delhi Airport
(Terminal 1)
14:20 hrs, {out} 15:35 hrs, {out}
6E 3402 (A321) {on} Check-in/Bag Drop Closes: 18:05 hrs
Delhi Travel Time 3h 20m Kochi
19:05 hrs, {on} 22:25 hrs, {on}
*Booking Date reflects in UTC (Greenwich Mean Time), all other timings are as per local TIME
https://www.example.com 1 of 2
20/12/26, 9:15 PM
1 LKO - COK Check-in: 15KG, Cabin: Up to 7KG
Total fare ₹9,870
For example: to know the status for 6E-333 for 11th February send "6E 333 1102" to the number.
The airline will return the taxes.
You cannot change Bengaluru to Mysuru into Mysuru to Bengaluru."""
KEPT = {
    "origin": "Lucknow",
    "destination": "Kochi",
    "time": "14:20",
    "airline": "IndiGo",
    "flight": "6E 1201",
    "price": 9870,
    "people": 1,
    "booked_on": date(2026, 12, 16),
    "booked_at": "20:40",
}


@pytest.mark.parametrize(
    "on", ["09 Jan 2027", "10 Jan 2027"]
)  # the second flight: also after midnight
def test_a_printed_itinerary_with_a_change_of_planes(on):
    found = read(PRINTED.format(out="09 Jan 2027", on=on), TODAY)
    assert found.model_dump(exclude_none=True) == KEPT | {"day": date(2027, 1, 9)}


def test_a_flight_of_the_past_keeps_its_day_and_says_so():
    text = PRINTED.format(out="18 Dec 2026", on="18 Dec 2026")
    found = read(text, date(2026, 12, 30))
    assert found.model_dump(exclude_none=True) == KEPT | {"day": date(2026, 12, 18), "left": True}
    assert read(text, date(2026, 12, 18)).left is None  # it can still be before the flight


def test_a_flight_of_the_past_with_no_year_is_not_in_the_next_year():
    text = "Booked on 1 Dec 2026\n6E 2341 DEL - GOI 07:05 Mon, 7 Dec"
    assert read(text, date(2026, 12, 30)).day == date(2026, 12, 7)


def test_two_trips_in_one_ticket_are_no_change_of_planes():
    found = read(PRINTED.format(out="09 Jan 2027", on="15 Jan 2027"), TODAY)
    assert (found.origin, found.destination, found.day) == (None, None, None)
    # Three ways in a triangle: no source sells it as one flight.
    found = read("LKO-DEL 9 Jan 2027, DEL-COK 9 Jan 2027, COK-LKO 9 Jan 2027", TODAY)
    assert (found.origin, found.destination) == (None, None)


@pytest.mark.parametrize("back", ["14 Jan 2027", "10 Jan 2027"])
def test_both_ways_with_a_change_of_planes(back):
    text = f"""Round trip
LKO-DEL 6E 1201 9 Jan 2027 14:20
DEL-COK 6E 3402 9 Jan 2027 19:05
COK-DEL 6E 3403 {back} 08:00
DEL-LKO 6E 1202 {back} 13:00"""
    found = read(text, TODAY)
    ends = (found.origin, found.destination, str(found.day), f"{found.back:%d Jan %Y}")
    assert ends == ("Lucknow", "Kochi", "2027-01-09", back)


def test_the_day_of_the_booking_next_to_the_flight_is_no_flight_day():
    text = "Confirmed on 16 Dec 2026.\nDEL to GOI 6E 2341 Fri 22 Jan 2027, 07:50"
    assert read(text, TODAY).day == date(2027, 1, 22)


def test_a_way_back_on_the_next_day_is_no_landing_after_midnight():
    text = "DEL-GOI 6E 1201 9 Jan 2027 14:20\nGOI-DEL 6E 1202 10 Jan 2027 08:00"
    found = read(text, TODAY)
    assert (str(found.day), str(found.back)) == ("2027-01-09", "2027-01-10")


def test_the_sum_to_pay_wins_over_its_parts():
    assert read("Fare Rs. 4,100\nTaxes Rs. 1,012\nNet Payable: Rs. 5,112/-", TODAY).price == 5112


def test_a_booking_date_with_no_year_under_its_title_is_no_flight_day():
    found = read("Status Booking Date\nCONFIRMED 16 Dec\n6E 2341 DEL - GOI 18 Jan 2027", TODAY)
    assert (str(found.booked_on), str(found.day)) == ("2026-12-16", "2027-01-18")


@pytest.mark.parametrize(
    "piece",
    [
        "Delhi to ",
        "18 Jan ",
        "Total ",
        "₹",
        "1,",
        "booked on ",
        "6E ",
        "\n",
        "DEL ",
        "9",
        "6E 234 18 Jan ",
        "Mr A ",
    ],
)
def test_a_long_text_takes_no_long_time(piece):
    began = time.perf_counter()
    read((piece * 20_000)[:20_000], TODAY)
    assert time.perf_counter() - began < 1


def test_many_routes_take_no_long_time():
    codes = list(AIRPORTS)
    pairs = " ".join(f"{a}-{b}" for a in codes for b in codes if a != b)[:20_000]
    start = time.process_time()  # the work, without the waiting of a busy computer
    assert read(pairs, TODAY).origin is None
    assert time.process_time() - start < 0.5  # 0.04 s. It was 0.9 s when it tried all of them

"""The reader of a pasted ticket. The texts are made up, in the style of real emails."""

import time
from datetime import date

import pytest

from agent.ticket import read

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


@pytest.mark.parametrize(
    "piece", ["Delhi to ", "18 Jan ", "Total ", "₹", "1,", "booked on ", "6E ", "\n", "DEL ", "9"]
)
def test_a_long_text_takes_no_long_time(piece):
    began = time.perf_counter()
    read((piece * 20_000)[:20_000], TODAY)
    assert time.perf_counter() - began < 1

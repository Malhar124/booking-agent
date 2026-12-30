"""Saved flights: the free 48 hours, the price now, and the calendar file."""

import re
from datetime import date, datetime

import pytest

from agent.bookings import Booking, calendar, compare, guard
from agent.dates import INDIA
from agent.travel import Offer

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=INDIA)


def booking(**changes) -> Booking:
    flight = {
        "origin": "New Delhi",
        "destination": "Goa",
        "day": "2027-01-18",
        "time": "07:05",
        "airline": "IndiGo",
        "price": 6150,
        "people": 1,
        "booked_on": "2026-12-16",
        "booked_at": "14:30",
        "direct": True,
    }
    return Booking.model_validate(flight | changes)


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=INDIA)


# --- The free 48 hours: DGCA, CAR Section 3, Series M, Part II, paragraph 3 (e) ------------------


@pytest.mark.parametrize(
    ("changes", "now", "state"),
    [
        ({}, at(16, 14, 30), "free"),
        ({}, at(18, 14, 29), "free"),
        ({}, at(18, 14, 30), "over"),  # 48 hours, to the minute
        ({"booked_at": None}, at(17, 23, 59), "free"),  # no time: from the start of that day
        ({"booked_at": None}, at(18, 0), "over"),
        ({"day": "2026-12-23"}, NOW, "free"),  # 7 days
        ({"day": "2026-12-22"}, NOW, "no"),  # 6 days
        ({"day": "2026-12-22", "direct": False}, NOW, "no"),
        ({"direct": False}, NOW, "ask"),
        ({"direct": False}, at(18, 14, 30), "over"),
        ({"day": "2026-12-17", "time": "12:00"}, NOW, "left"),
        ({"day": "2026-12-17", "time": "12:01"}, NOW, "no"),
    ],
)
def test_when_a_ticket_can_be_cancelled_for_free(changes, now, state):
    assert guard(booking(**changes), now).state == state


def test_only_a_ticket_of_the_airline_itself_gets_the_promise():
    free, ask = guard(booking(), NOW).text, guard(booking(direct=False), NOW).text
    assert free.startswith("You can cancel or change this ticket for free until December 18th")
    assert "14:30" in free
    assert "do not count on" in ask and "You can cancel" not in ask


def test_it_says_that_it_counts_from_the_start_of_the_day():
    assert "start of that day" in guard(booking(booked_at=None), NOW).text
    assert "start of that day" not in guard(booking(), NOW).text


def test_after_the_48_hours_the_taxes_still_come_back():
    """Paragraph 3 (d): also for a ticket that is not refundable."""
    for late in (guard(booking(), at(19, 9)), guard(booking(day="2026-12-20"), NOW)):
        assert "taxes" in late.text


# --- The price now --------------------------------------------------------------------------------


def offer(price: int, time="07:05", airline="IndiGo", source="Google Flights") -> Offer:
    return Offer(
        kind="flight",
        option={"airlines": airline, "outbound_departure_time": time},
        price=price,
        day="2027-01-18",
        airlines=[airline],
        time=time,
        source=source,
    )


def test_the_same_flight_costs_less_now():
    found = compare(booking(), [offer(5000, "09:00", "SpiceJet"), offer(5400)])
    assert found.text.startswith("Your flight costs ₹5,400 now. You paid ₹6,150: ₹750 less.")
    assert found.offer.price == 5400
    assert "SpiceJet at 09:00" in found.text and "₹5,000" in found.text


def test_the_old_ticket_goes_last():
    """Each step can fail, and the user must still have a ticket."""
    steps = compare(booking(), [offer(5400)]).steps
    assert "refund" in steps[1] and "Do not confirm" in steps[1]
    assert steps[-1].index("buy the new ticket first") < steps[-1].index("cancel the old one")
    assert "₹5,400" in steps[-1]  # the refund must be more than this
    assert "you have paid for both" in steps[-1]


def test_the_user_compares_the_fare_too():
    """The search gives the cheapest fare: the old ticket can have bags or a better class."""
    assert "same class and bags" in compare(booking(), [offer(5400)]).steps[0]


def test_only_the_flight_out_of_a_return_ticket_is_compared():
    """No source gives the flight back that the user has."""
    found = compare(booking(back="2027-01-21"), [offer(5400)])
    assert found.text.startswith(
        "Your flight out, with a flight back that can be another one, costs"
    )
    assert "flight back" not in compare(booking(), [offer(5400)]).text


def test_what_the_source_does_not_say_is_named():
    seats = offer(5400).model_copy(update={"open": ["seats for 3 people"]})
    assert "Not checked: seats for 3 people." in compare(booking(people=3), [seats]).text
    assert "Not checked" not in compare(booking(), [offer(5400)]).text


@pytest.mark.parametrize(("price", "words"), [(6150, "the same"), (7000, "₹850 more")])
def test_no_steps_when_the_price_did_not_fall(price, words):
    found = compare(booking(), [offer(price)])
    assert words in found.text and found.steps == [] and found.offer is None


def test_another_flight_of_the_day_is_named_when_it_costs_less_than_the_ticket():
    found = compare(booking(), [offer(6500), offer(5000, "09:00", "SpiceJet")])
    assert found.offer.airlines == ["SpiceJet"] and found.steps
    found = compare(booking(), [offer(5000, "09:00", "SpiceJet")])
    assert "does not show your flight" in found.text and found.offer.price == 5000
    assert compare(booking(), [offer(6400, "09:00", "SpiceJet")]).offer is None


@pytest.mark.parametrize(("mine", "other"), [(7000, 6400), (5400, 5400)])
def test_another_flight_is_not_named_when_it_saves_nothing(mine, other):
    found = compare(booking(), [offer(other, "09:00", "SpiceJet"), offer(mine)])
    assert "SpiceJet" not in found.text and "lowest" not in found.text


def test_a_change_of_planes_can_be_another_connection():
    found = compare(booking(), [offer(5400).model_copy(update={"stops": 1})])
    assert (
        "change of planes at 07:05, which can be another one than yours, costs ₹5,400" in found.text
    )
    assert "Your flight" not in found.text


def test_the_same_airline_at_another_time_is_another_flight():
    assert "does not show your flight" in compare(booking(), [offer(5000, "09:00")]).text


def test_a_longer_name_of_the_airline_is_the_same_airline():
    found = compare(booking(airline="Indigo Airlines"), [offer(5400)])
    assert found.text.startswith("Your flight costs")


def test_the_same_time_of_another_airline_is_another_flight():
    found = compare(booking(airline="Air India"), [offer(5000, airline="Air India Express")])
    assert "does not show your flight" in found.text


def test_an_old_price_is_not_called_a_price_of_now():
    found = compare(booking(), [offer(5400, source="Aviasales")])
    assert " now" not in found.text + " ".join(found.steps)


# --- The calendar file: RFC 5545 -----------------------------------------------------------------


def events(ics: str) -> list[dict[str, str]]:
    lines = ics.replace("\r\n ", "").split("\r\n")
    out: list[dict[str, str]] = []
    for line in lines:
        if line == "BEGIN:VEVENT":
            out.append({})
        elif out and ":" in line:
            name, value = line.split(":", 1)
            out[-1].setdefault(name, value)
    return out


def test_the_calendar_has_the_end_of_the_free_time_the_check_in_and_the_flight():
    ics = calendar("a" * 32, booking(flight="6E 2341"), NOW)
    cancel, check_in, flight = events(ics)
    assert cancel["DTSTART"] == "20261218T030000Z"  # 6 hours before 14:30 in India
    assert check_in["DTSTART"] == "20270117T013500Z"  # a day before the flight
    assert flight["DTSTART"] == "20270118T013500Z"  # 07:05 in India
    assert flight["SUMMARY"] == r"IndiGo 6E 2341: New Delhi to Goa"
    assert len({e["UID"] for e in events(ics)}) == 3
    assert ics.count("BEGIN:VALARM") == ics.count("ACTION:DISPLAY") == 3
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))
    assert "\n" not in ics.replace("\r\n", "")


def test_a_second_file_changes_the_events_of_the_first_one():
    """A calendar puts an event in the place of the one with the same UID."""
    first = {e["UID"]: e["SUMMARY"] for e in events(calendar("a" * 32, booking(), NOW))}
    later = {e["UID"]: e["SUMMARY"] for e in events(calendar("a" * 32, booking(), at(19, 9)))}
    assert len(first) == 3 and len(later) == 2
    assert later.items() <= first.items()


def test_no_reminder_of_something_that_is_over():
    assert len(events(calendar("a" * 32, booking(), at(18, 8, 29)))) == 3
    assert len(events(calendar("a" * 32, booking(), at(18, 8, 30)))) == 2  # still free, 6 hours
    assert len(events(calendar("a" * 32, booking(), at(19, 9)))) == 2
    assert len(events(calendar("a" * 32, booking(day="2026-12-18", time="06:00"), NOW))) == 1


def test_a_ticket_of_a_portal_gets_no_promise_in_the_calendar():
    cancel = events(calendar("a" * 32, booking(direct=False), NOW))[0]
    assert "free" not in cancel["SUMMARY"].lower()
    assert "do not count on" in cancel["DESCRIPTION"]


def test_a_long_line_is_cut_between_letters_and_not_in_one():
    name = "इंडिगो एयरलाइंस विमान सेवा भारत"
    file = calendar("a" * 32, booking(airline=name), NOW)
    assert all(len(line.encode()) <= 75 for line in file.split("\r\n"))
    assert events(file)[-1]["SUMMARY"] == f"{name}: New Delhi to Goa"


@pytest.mark.parametrize("field", ["airline", "flight", "time", "booked_at"])
def test_no_line_of_the_calendar_comes_from_a_user(field):
    with pytest.raises(ValueError):
        booking(**{field: "IndiGo\r\nATTACH:https://evil.example"})


def test_the_flight_back_counts_for_the_last_day():
    assert booking().last_day == date(2027, 1, 18)
    assert booking(back="2027-01-21").last_day == date(2027, 1, 21)


def test_a_time_is_a_time():
    for time in ("7:05", "24:00", "12:60", "", "aa:bb"):
        with pytest.raises(ValueError):
            booking(time=time)
    assert re.fullmatch(r"\d\d:\d\d", booking().time)

from datetime import date

import pytest

from agent import india
from agent.cities import known_city
from agent.money import money

STAY = "2027-01-14"


@pytest.mark.parametrize(
    "price, with_tax",
    [
        (600, 630),
        (1000, 1050),
        (1001, 1051),
        (7499, 7874),
        (7500, 7875),
        (7501, 8851),
        (7600, 8968),
    ],
)
def test_the_tax_of_a_room_changes_above_7500(price, with_tax):
    assert price + india.room_tax(price, STAY) == with_tax


def test_no_rate_is_guessed_for_a_day_before_the_first_one():
    assert india.room_tax(5000, "2025-09-21") is None


@pytest.mark.parametrize("most", [1, 500, 1050, 7874, 7875, 7876, 8850, 8851, 8968, 20000])
def test_the_highest_price_before_tax_for_a_limit_with_tax(most):
    price = india.before_tax(most, STAY)
    fits = [p for p in range(most + 1) if p + (india.room_tax(p, STAY) or 0) <= most]
    assert price == max(fits)


def test_every_date_of_the_holiday_file_is_in_its_year():
    assert len(india.HOLIDAYS) == 16  # 17 holidays, two of them on August 15th
    assert india.holiday("2027-01-26") == "Republic Day"
    assert india.holiday("2027-08-15") == "Independence Day and Id-e-Milad (depends on the moon)"
    assert india.holiday("2027-01-27") is None
    assert {day.year for day in india.HOLIDAYS} == {2027}


@pytest.mark.parametrize(
    "holiday, first, last, leave",
    [
        ("2027-01-26", "2027-01-23", "2027-01-26", ["2027-01-25"]),
        ("2027-03-10", "2027-03-06", "2027-03-10", ["2027-03-08", "2027-03-09"]),
        ("2027-03-23", "2027-03-20", "2027-03-23", ["2027-03-22"]),
        ("2027-03-26", "2027-03-26", "2027-03-28", []),
        ("2027-04-15", "2027-04-15", "2027-04-19", ["2027-04-16"]),  # Monday is a holiday too
        ("2027-04-19", "2027-04-17", "2027-04-19", []),
        ("2027-05-17", "2027-05-15", "2027-05-17", []),
        ("2027-05-20", "2027-05-20", "2027-05-23", ["2027-05-21"]),
        ("2027-06-16", "2027-06-12", "2027-06-16", ["2027-06-14", "2027-06-15"]),
        ("2027-08-25", "2027-08-21", "2027-08-25", ["2027-08-23", "2027-08-24"]),
        ("2027-10-29", "2027-10-29", "2027-10-31", []),
    ],
)
def test_the_long_weekend_of_each_holiday_on_a_weekday(holiday, first, last, leave):
    got = india.long_weekend(date.fromisoformat(holiday))
    assert got
    assert (got.first.isoformat(), got.last.isoformat()) == (first, last)
    assert [d.isoformat() for d in got.leave] == leave


@pytest.mark.parametrize(
    "day", ["2027-08-15", "2027-10-02", "2027-10-09", "2027-11-14", "2027-12-25"]
)
def test_a_holiday_on_a_weekend_makes_no_long_weekend(day):
    assert india.long_weekend(date.fromisoformat(day)) is None


def test_the_tip_for_a_flexible_trip_names_the_leave():
    tip = india.leave_tip("2027-01-01", "2027-01-31", 3)
    assert tip == "Republic Day is Tuesday January 26th. Take Monday off and get 4 days."
    assert india.leave_tip("2027-01-01", "2027-01-31", 4) is None  # 5 days are needed
    assert india.leave_tip("2027-02-01", "2027-02-28", 2) is None


@pytest.mark.parametrize(
    "journey, opens",
    [
        ("2027-01-14", "2026-11-15"),
        ("2026-11-05", "2026-09-06"),  # these five: Business Today, 2026-09-08
        ("2026-11-06", "2026-09-07"),
        ("2026-11-07", "2026-09-08"),
        ("2026-11-08", "2026-09-09"),
        ("2026-11-09", "2026-09-10"),
        ("2027-01-01", "2026-11-02"),
        ("2027-01-31", "2026-12-02"),
        ("2027-02-28", "2026-12-30"),
        ("2027-03-01", "2026-12-31"),
        ("2027-03-02", "2027-01-01"),
        ("2027-03-23", "2027-01-22"),
        ("2027-04-30", "2027-03-01"),
        ("2027-05-01", "2027-03-02"),
        ("2027-06-30", "2027-05-01"),
        ("2027-08-15", "2027-06-16"),
        ("2027-10-29", "2027-08-30"),
        ("2027-12-25", "2027-10-26"),
        ("2028-02-29", "2027-12-31"),
        ("2028-03-01", "2028-01-01"),  # over February 29th
    ],
)
def test_train_booking_opens_60_days_before(journey, opens):
    assert india.train_opens(journey).isoformat() == opens


def test_the_train_line_says_that_no_price_was_checked():
    line = india.train_tip("2027-03-02", date(2026, 12, 26))
    assert line == "Train: not checked. See IRCTC. Booking opens on January 1st at 08:00."
    line = india.train_tip("2027-01-14", date(2026, 12, 26))
    assert line == "Train: not checked. See IRCTC. Booking opened on November 15th."


@pytest.mark.parametrize(
    "said, airports",
    [
        ("Goa", "GOI,GOX"), ("Panjim", "GOI,GOX"), ("Panaji", "GOI,GOX"),
        ("Mumbai", "BOM,NMI"), ("Bombay", "BOM,NMI"), ("Navi Mumbai", "BOM,NMI"),
        ("Delhi", "DEL,DXN"), ("New Delhi", "DEL,DXN"), ("Noida", "DEL,DXN"),
        ("Gurgaon", "DEL,DXN"), ("Gurugram", "DEL,DXN"),
        ("Bangalore", "BLR"), ("Bengaluru", "BLR"), ("Calcutta", "CCU"), ("Kolkata", "CCU"),
        ("Madras", "MAA"), ("Chennai", "MAA"), ("Pondicherry", "PNY"), ("Puducherry", "PNY"),
        ("Cochin", "COK"), ("Trivandrum", "TRV"), ("Calicut", "CCJ"), ("Baroda", "BDQ"),
        ("Banaras", "VNS"), ("Allahabad", "IXD"), ("Vizag", "VTZ"), ("Mysuru", "MYQ"),
        ("Simla", "SLV"), ("Poona", "PNQ"), ("Trichy", "TRZ"),
    ],
)  # fmt: skip
def test_the_airports_of_a_city_by_any_of_its_names(said, airports):
    city = known_city(said)
    assert city and ",".join(india.airports(city[0]) or []) == airports


def test_a_city_abroad_has_no_indian_rules():
    assert india.airports("NYC") is None
    assert india.is_in_india("Goa") and not india.is_in_india("Bali")
    assert not india.is_in_india("Springfield")


@pytest.mark.parametrize(
    "n, text",
    [(999, "₹999"), (45000, "₹45,000"), (120000, "₹1,20,000"), (12345678, "₹1,23,45,678")],
)
def test_amounts_have_indian_groups(n, text):
    assert money(n, "INR") == text


def test_dollars_keep_their_groups():
    assert money(1234567, "USD") == "$1,234,567"

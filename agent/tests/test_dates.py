from datetime import date

import pytest

from agent.dates import to_count, to_date

TODAY = date(2026, 12, 15)  # a Tuesday


@pytest.mark.parametrize(
    ("said", "iso"),
    [
        ("March 5th", "2027-03-05"),  # already past this year: next year
        ("december 20", "2026-12-20"),
        ("5th of March", "2027-03-05"),
        ("the 2nd of March", "2027-03-02"),
        ("Mar 3", "2027-03-03"),
        ("March 5th, 2028", "2028-03-05"),
        ("the 20th", "2026-12-20"),
        ("the 13th", "2027-01-13"),  # a past day of this month: next month
        ("6th of this month", "2027-01-06"),
        ("today", "2026-12-15"),
        ("tomorrow", "2026-12-16"),
        ("day after tomorrow", "2026-12-17"),
        ("Friday", "2026-12-18"),
        ("next Monday", "2026-12-21"),
        ("this Tuesday", "2026-12-15"),
        ("Tuesday", "2026-12-22"),  # said on a Tuesday: next week
        ("2027-04-01", "2027-04-01"),
    ],
)
def test_a_said_date_becomes_the_next_matching_day(said, iso):
    assert to_date(said, TODAY) == iso


@pytest.mark.parametrize("said", ["soon", "February 30", "the 32nd", "", "2026-02-30"])
def test_a_date_that_cannot_be_read_is_none(said):
    assert to_date(said, TODAY) is None


def test_a_count_may_be_digits_or_a_number_word():
    assert [to_count(s) for s in ("3", "three", " 2 ", "ten", "many", "0", "")] == [
        3,
        3,
        2,
        10,
        None,
        None,
        None,
    ]


def test_a_count_may_have_its_unit():
    # The extractor keeps the user's words, so an answer "3 nights" arrives with the unit.
    said = ("3 nights", "1 night", "two days", "4 people", "2 weeks", "100 nights", "3 March")
    assert [to_count(s) for s in said] == [3, 1, 2, 4, None, None, None]


def test_a_count_no_booking_site_takes_is_not_read():
    # 3,000,000 nights overflowed the checkout date; "²" passes isdigit() but not int().
    assert [to_count(s) for s in ("99", "100", "3000000", "²")] == [99, None, None, None]

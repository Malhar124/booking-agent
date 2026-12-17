from datetime import date

import pytest

from agent.dates import clock_times, month_days, say_date, to_count, to_date, trip_days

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


@pytest.mark.parametrize(
    ("said", "times"),
    [
        ("19:00", {"19:00"}),
        ("a table at 7 pm", {"19:00"}),
        ("7:30pm or 8 p.m.", {"19:30", "20:00"}),
        ("12:15 PM", {"12:15"}),
        ("12 am", {"00:00"}),
        ("evening 4:45", {"16:45"}),
        ("night 8:45", {"20:45"}),
        ("8 in the night", {"20:00"}),
        ("half past 11 in the morning", {"11:30"}),
        ("a quarter past 12 in the afternoon", {"12:15"}),
        ("quarter to 2 in the afternoon", {"13:45"}),
        ("a quarter to 12 in the morning", {"11:45"}),
        ("quarter to 12 at night, or 12 at night", {"23:45", "00:00"}),
        ("3 o'clock in the morning", {"03:00"}),
        ("seven am", {"07:00"}),
        ("2 people on March 12th for 1 night", set()),  # numbers that are not times
        ("at 7", set()),  # morning or evening: not known
        ("25:00 or 7:75", set()),
    ],
)
def test_clock_times(said, times):
    assert clock_times(said) == times


def test_month_days_gives_the_words_of_each_day():
    said = "Leave MARCH 5TH, back on the 12th of March 2027 or 2027-04-01"
    assert month_days(said) == {
        (3, 5): "MARCH 5TH",
        (3, 12): "12th of March 2027",
        (4, 1): "2027-04-01",
    }


@pytest.mark.parametrize("said", ["APR\u0130L 5", "apr\u0131l 5", "augu\u017ft 5"])
def test_a_month_with_a_letter_like_a_latin_one_is_no_month(said):
    assert month_days(said) == {}
    to_date(said, TODAY)  # raises nothing


@pytest.mark.parametrize(
    ("day", "said"),
    [
        (1, "May 1st"),
        (2, "May 2nd"),
        (3, "May 3rd"),
        (11, "May 11th"),
        (13, "May 13th"),
        (22, "May 22nd"),
    ],
)
def test_a_date_is_written_in_the_form_that_is_read(day, said):
    assert say_date(date(2027, 5, day)) == said
    assert to_date(said, date(2027, 2, 1)) == f"2027-05-{day:02}"


@pytest.mark.parametrize(
    ("said", "days"),
    [
        # one start, or a start and an end
        ("Delhi to Goa on January 14th", ("2027-01-14", "2027-01-14", None)),
        ("3 nights from January 14th", ("2027-01-14", "2027-01-14", 3)),
        ("January 14 to 17", ("2027-01-14", "2027-01-14", 3)),
        ("14-17 January", ("2027-01-14", "2027-01-14", 3)),
        ("from 28 January to 2 February", ("2027-01-28", "2027-01-28", 5)),
        ("leaving January 12th and back on January 17th", ("2027-01-12", "2027-01-12", 5)),
        ("30 December to 3 January", ("2026-12-30", "2026-12-30", 4)),
        ("2027-01-14 to 2027-01-17", ("2027-01-14", "2027-01-14", 3)),
        ("tomorrow for a week", ("2026-12-16", "2026-12-16", 7)),
        ("next Friday, two nights", ("2026-12-18", "2026-12-18", 2)),
        # days to choose from
        ("3 nights in January", ("2027-01-01", "2027-01-31", 3)),
        ("in December", ("2026-12-15", "2026-12-31", None)),  # not a day that is past
        ("3 nights, any time from 10 to 20 January", ("2027-01-10", "2027-01-20", 3)),
        ("sometime between 1 and 15 February", ("2027-02-01", "2027-02-15", None)),
        ("the first week of February", ("2027-02-01", "2027-02-07", None)),
        ("the last week of February", ("2027-02-22", "2027-02-28", None)),
        ("the second half of March", ("2027-03-16", "2027-03-31", None)),
        ("in mid-March", ("2027-03-11", "2027-03-20", None)),
        ("late March", ("2027-03-21", "2027-03-31", None)),
        ("january me goa trip", ("2027-01-01", "2027-01-31", None)),
        ("a March trip", ("2027-03-01", "2027-03-31", None)),
        # a count next to a month is no day
        ("21st january 2 nights", ("2027-01-21", "2027-01-21", 2)),
        ("20-23 jan 4 star hotel", ("2027-01-20", "2027-01-20", 3)),
        ("14-17 jan 2 people", ("2027-01-14", "2027-01-14", 3)),
        # nothing about days
        ("a hotel in Goa for 2 people", (None, None, None)),
        ("Make it 4 nights", (None, None, 4)),
        ("I may go to Goa", (None, None, None)),
        ("January 14 and 2 people", ("2027-01-14", "2027-01-14", None)),
    ],
)
def test_the_days_of_a_trip(said, days):
    assert trip_days(said, TODAY) == days

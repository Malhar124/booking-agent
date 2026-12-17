import pytest

from agent.cities import said_cities


@pytest.mark.parametrize(
    ("message", "origin", "destination"),
    [
        ("A nonstop flight from Bombay to Goa on January 12th for 2 people", "Bombay", "Goa"),
        ("delhi to goa tomorrow", "delhi", "goa"),
        ("fly to New Delhi from Navi Mumbai", "Navi Mumbai", "New Delhi"),
        ("from Pune to Washington, D.C. please", "Pune", "Washington, D.C"),
        ("I want to go to Goa", None, "Goa"),
        ("from Delhi to Goa, and return from Goa on the 15th", "Delhi", "Goa"),
        ("change the departure city to Delhi", None, None),
        ("from Delhi or from Mumbai to Goa", None, "Goa"),  # two origins: the user must say which
        ("I want to go to Goalpara", None, None),
        ("a flight from Boston to Denver", None, None),  # not in the table: the model reads them
        ("is Goa nice?", None, None),
    ],
)
def test_from_and_to_give_the_cities_of_the_table(message, origin, destination):
    said = {"origin_city": origin, "destination_city": destination}
    assert said_cities(message) == {k: v for k, v in said.items() if v}

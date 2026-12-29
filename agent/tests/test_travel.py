import asyncio
import contextlib
import json
import re
from datetime import date
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from agent.cities import NAMES, plain
from agent.travel import Travel, checks, safe_link

TODAY = date(2026, 12, 15)


def city(name, code, country, country_name, weight):
    return {"name": name, "code": code, "country_code": country} | {
        "country_name": country_name,
        "weight": weight,
    }


PLACES = {
    "New York": [{"type": "city", "code": "NYC", "name": "New York"}],
    "Chicago": [{"type": "city", "code": "CHI", "name": "Chicago"}],
    "Philo": [city("Belize City", "BZE", "BZ", "Belize", 52)],
    "San Jose": [
        city("San Jose", "SJO", "CR", "Costa Rica", 3008),
        city("San Jose Del Cabo", "SJD", "MX", "Mexico", 1257),
        city("San Jose", "SJC", "US", "United States", 348),
    ],
    "London": [
        city("London", "LON", "GB", "United Kingdom", 120995),
        city("London", "YXU", "CA", "Canada", 5),
    ],
    "York": [city("New York", "NYC", "US", "United States", 40325)],
    "Mexico": [city("Mexico City", "MEX", "MX", "Mexico", 9000)],
}
AIRLINES = [{"code": "DL", "name": "Delta Air Lines"}, {"code": "UA", "name": "United Airlines"}]
TICKETS = [
    {
        "airline": "UA",
        "price": 120,
        "transfers": 0,
        "return_transfers": 0,
        "origin_airport": "LGA",
        "destination_airport": "MDW",
        "departure_at": "2027-03-05T07:05:00-05:00",
        "link": "/search/NYC0503CHI1?t=UA1",
    },
    {
        "airline": "DL",
        "price": 1450,
        "transfers": 1,
        "departure_at": "2027-03-05T18:40:00-05:00",
        "link": "/search/NYC0503CHI1?t=DL7",
    },
    {
        "airline": "DL",
        "price": 99,
        "departure_at": "2027-03-05T09:00:00-05:00",
        "link": "@evil.example/x",
    },
    {
        "airline": "DL",
        "price": "not a price",
        "departure_at": "2027-03-05T09:00:00-05:00",
        "link": "/x",
    },
]
HOTELS = [
    {"name": "Canyon Studio", "type": "vacation rental", "link": "https://rent.example/"},
    {
        "name": "Bahia Resort Hotel",
        "type": "hotel",
        "link": "https://www.bahiahotel.com/",
        "ratePerNight": {"lowest": "$270", "extractedLowest": 270},
        "overallRating": 4.2778506,  # as the API sends it
        "reviews": 2140,
    },
    {
        "name": "The Plain Inn",
        "link": "http://plain.example/",
    },  # not https: a Booking.com search instead
    {"link": "https://no-name.example/"},
]
AIRPORTS = {  # the place lookup, for airports only
    "New York": [
        {"type": "airport", "code": "JFK", "city_code": "NYC", "weight": 16358},
        {"type": "airport", "code": "LGA", "city_code": "NYC", "weight": 3968},
        {"type": "airport", "code": "JRB", "city_code": "NYC", "weight": 1},  # no airline flights
        {"type": "airport", "code": "ORF", "city_code": "ORF", "weight": 900},  # another city
    ]
}


def leg(airline, start, at, end):
    return {
        "airline": airline,
        "departureAirport": {"id": start, "name": "A", "time": f"2027-03-05 {at}"},
        "arrivalAirport": {"id": end, "name": "B", "time": "2027-03-05 23:10"},
    }


GOOGLE_URL = "https://www.google.com/travel/flights/search?tfs=abc"
GOOGLE = {  # as HasData sends it: one hour digit, two lists
    "requestMetadata": {"status": "ok", "url": GOOGLE_URL},
    "bestFlights": [{"price": 1239, "flights": [leg("Alaska", "JFK", "7:00", "ORD")]}],
    "otherFlights": [
        {
            "price": 180,
            "flights": [leg("United", "LGA", "18:40", "DEN"), leg("Delta", "DEN", "21:00", "MDW")],
        },
        {"flights": [leg("Frontier", "LGA", "9:00", "MDW")]},  # no price
        {"price": 90, "flights": []},
    ],
}
NO_PRICES = httpx.Response(200, json={"success": True, "data": []})
ONE_WAY = {"origin_city": "New York", "destination_city": "Chicago", "departure_date": "March 5th"}
STAY = {"destination": "San Diego", "check_in_date": "March 10th", "number_of_days": "3"}


def travel(seen, token="tp-token", key="hd-key", prices=None, hotels=None, google=None, **kw):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        url = request.url
        if url.host == "autocomplete.travelpayouts.com":
            table = AIRPORTS if url.params["types[]"] == "airport" else PLACES
            return httpx.Response(200, json=table.get(url.params["term"], []))
        if url.path == "/data/en/airlines.json":
            return httpx.Response(200, json=AIRLINES)
        if url.path == "/aviasales/v3/prices_for_dates":
            return prices or httpx.Response(
                200, json={"success": True, "currency": "usd", "data": TICKETS}
            )
        if url.path == "/scrape/google/flights":
            return google or httpx.Response(200, json=GOOGLE)
        if url.host == "api.hasdata.com":
            return hotels or httpx.Response(200, json={"status": "ok", "properties": HOTELS})
        return httpx.Response(404)

    return Travel(token, key, transport=httpx.MockTransport(handler), today=lambda: TODAY, **kw)


@pytest.mark.parametrize(
    ("said", "region", "code", "read"),
    [
        ("Goa", "in", "GOI", ""),  # the service says Genoa, whose code is GOA
        ("Bombay", "in", "BOM", ""),
        ("gurgaon", "in", "DEL", ""),
        ("Goa, India", "in", "GOI", ""),
        ("Washington, D.C.", "us", "WAS", ""),
        ("NYC", "us", "NYC", ""),
        ("Mexico", "in", "MEX", ""),
        ("London", "in", "LON", ""),  # nobody means the one in Canada
        ("San Jose", "in", "SJO", "I read San Jose as San Jose, Costa Rica."),
        ("San Jose", "us", "SJC", "I read San Jose as San Jose, United States."),
    ],
)
async def test_a_city_is_the_one_that_the_user_means(said, region, code, read):
    args = ONE_WAY | {"destination_city": said}
    found = await travel([], region=region).search("SearchOnewayFlight", args)
    assert f"0503{code}1" in found.link
    assert found.read == read


@pytest.mark.parametrize(
    ("said", "ask", "guess"),
    [
        ("Banglore", "Did you mean Bengaluru?", "Bengaluru"),
        ("Dehli", "Did you mean New Delhi?", "New Delhi"),
        ("York", "Did you mean New York?", "New York"),
        ("Philo", "Did you mean Philadelphia?", "Philadelphia"),  # the service says Belize City
        ("Nowhere", "Which city do you fly to?", None),
    ],
)
async def test_a_city_with_another_name_is_asked_and_never_searched(said, ask, guess):
    seen = []
    found = await travel(seen).search("SearchOnewayFlight", ONE_WAY | {"destination_city": said})
    assert found.note == f"I do not know an airport in {said}. {ask}"
    assert (found.options, found.link) == ([], "")
    assert found.guess == ({"destination_city": guess} if guess else {})
    assert {r.url.host for r in seen} <= {"autocomplete.travelpayouts.com"}


def test_each_name_in_the_table_means_one_city():
    names = [plain(n) for row in NAMES.values() for n in row.split(", ")]
    assert len(names) == len(set(names))
    assert all(re.fullmatch("[A-Z]{3}", code) for code in NAMES)


async def test_both_sources_get_the_currency_and_the_region_of_the_app():
    seen, rupees = [], {"currency": "INR", "region": "in"}
    found = await travel(seen, **rupees).search("SearchOnewayFlight", ONE_WAY)
    assert found.options[0]["price"] == "\u20b9120"
    asked = next(r.url.params for r in seen if "prices_for_dates" in r.url.path)
    assert (asked["currency"], asked["market"]) == ("inr", "in")
    await travel(seen, prices=NO_PRICES, **rupees).search("SearchOnewayFlight", ONE_WAY)
    stay = await travel(seen, **rupees).search("SearchHotel", STAY | {"max_price": "300"})
    assert stay.options[0]["price_per_night"] == "\u20b9270"  # from the number, not its text "$270"
    for name in ("flights", "hotels"):
        asked = next(r.url.params for r in seen if r.url.path.endswith(f"google/{name}"))
        assert (asked["currency"], asked["gl"]) == ("INR", "in")


async def test_flights_come_from_travelpayouts_with_airline_names_and_aviasales_links():
    seen = []
    found = await travel(seen).search("SearchOnewayFlight", ONE_WAY)
    assert found.options == [
        {
            "airlines": "United Airlines",
            "origin_airport": "LGA",
            "destination_airport": "MDW",
            "outbound_departure_time": "07:05",
            "number_stops": "0",
            "price": "$120",
            "link": "https://www.aviasales.com/search/NYC0503CHI1?t=UA1",
            "site": "Aviasales",
        },
        {
            "airlines": "Delta Air Lines",
            "outbound_departure_time": "18:40",
            "number_stops": "1",
            "price": "$1,450",
            "link": "https://www.aviasales.com/search/NYC0503CHI1?t=DL7",
            "site": "Aviasales",
        },
    ]  # the ticket with a link to another host and the one with a bad price are left out
    prices = next(r for r in seen if r.url.path.endswith("prices_for_dates"))
    assert prices.headers["X-Access-Token"] == "tp-token"
    assert "token" not in prices.url.params  # in a header, so the token is not in logged URLs
    assert dict(prices.url.params) | {"currency": "usd"} == {
        "origin": "NYC",
        "destination": "CHI",
        "departure_at": "2027-03-05",
        "one_way": "true",
        "currency": "usd",
        "market": "us",
        "sorting": "price",
        "limit": "30",
    }
    assert found.link == "https://www.aviasales.com/search/NYC0503CHI1"


async def test_a_round_trip_sends_the_return_date_and_the_link_has_both_dates():
    seen = []
    trip = ONE_WAY | {"return_date": "March 10th", "passengers": "two"}
    found = await travel(seen, token="", key="").search("SearchRoundtripFlights", trip)
    assert found.link == "https://www.aviasales.com/search/NYC0503CHI10032"
    assert found.options == [] and found.note == "Live flight prices are off."
    assert not [r for r in seen if r.url.host == "api.travelpayouts.com"]  # no token: no price call


async def test_a_round_trip_option_has_the_stops_of_both_ways():
    ticket = TICKETS[0] | {"return_at": "2027-03-10T18:59:00-06:00", "return_transfers": 1}
    body = {"success": True, "currency": "usd", "data": [ticket]}
    trip = ONE_WAY | {"return_date": "March 10th"}
    found = await travel([], prices=httpx.Response(200, json=body)).search(
        "SearchRoundtripFlights", trip
    )
    option = found.options[0]
    assert (option["number_stops"], option["return_stops"]) == ("0", "1")
    assert (option["origin_airport"], option["destination_airport"]) == ("LGA", "MDW")


async def test_an_airline_the_user_names_keeps_only_its_flights():
    found = await travel([]).search("SearchOnewayFlight", ONE_WAY | {"airlines": "Delta Airlines"})
    assert [o["airlines"] for o in found.options] == ["Delta Air Lines"]
    found = await travel([]).search("SearchOnewayFlight", ONE_WAY | {"airlines": "dontcare"})
    assert len(found.options) == 2
    alaska = ONE_WAY | {"airlines": "Alaska Airlines"}
    found = await travel([], key="").search("SearchOnewayFlight", alaska)
    assert found.note == "Aviasales has no recent Alaska Airlines price for this trip."


async def test_a_failed_price_call_gives_the_search_link_and_says_why():
    broken = travel([], key="", prices=httpx.Response(500))
    found = await broken.search("SearchOnewayFlight", ONE_WAY)
    assert found.options == []
    assert found.note == "The flight price service did not answer."
    assert found.link == "https://www.aviasales.com/search/NYC0503CHI1"


async def test_a_refused_token_is_named():
    refused = httpx.Response(401, text="Unauthorized")  # as the API sends it
    found = await travel([], key="", prices=refused).search("SearchOnewayFlight", ONE_WAY)
    assert found.note == "The flight price service refused the token."
    assert found.link == "https://www.aviasales.com/search/NYC0503CHI1"


async def test_no_recent_price_still_gives_the_search_link():
    found = await travel([], key="", prices=NO_PRICES).search("SearchOnewayFlight", ONE_WAY)
    assert found.note == "Aviasales has no recent price for this trip."
    assert found.link


async def test_google_flights_answers_when_travelpayouts_has_no_price():
    seen = []
    found = await travel(seen, prices=NO_PRICES).search("SearchOnewayFlight", ONE_WAY)
    assert found.options == [  # the cheapest first
        {
            "airlines": "United, Delta",
            "origin_airport": "LGA",
            "destination_airport": "MDW",
            "outbound_departure_time": "18:40",
            "number_stops": "1",
            "price": "$180",
            "link": GOOGLE_URL,
            "site": "Google Flights",
        },
        {
            "airlines": "Alaska",
            "origin_airport": "JFK",
            "destination_airport": "ORD",
            "outbound_departure_time": "07:00",
            "number_stops": "0",
            "price": "$1,239",
            "link": GOOGLE_URL,
            "site": "Google Flights",
        },
    ]
    assert (found.site, found.link, found.note) == ("Google Flights", GOOGLE_URL, "")
    call = next(r for r in seen if r.url.path == "/scrape/google/flights")
    assert call.headers["x-api-key"] == "hd-key" and "hd-key" not in str(call.url)
    assert dict(call.url.params) == {
        "departureId": "JFK,LGA",  # Google Flights takes no city code such as NYC
        "arrivalId": "CHI",  # the lookup knows no airport here: the city code must do
        "outboundDate": "2027-03-05",
        "type": "oneWay",
        "travelClass": "economy",
        "adults": "1",
        "currency": "USD",
        "gl": "us",
        "hl": "en",
        "sortBy": "price",
    }


async def test_a_travelpayouts_price_spends_no_credits():
    seen = []
    found = await travel(seen).search("SearchOnewayFlight", ONE_WAY)
    assert found.site == "Aviasales" and found.options
    assert not [r for r in seen if r.url.host == "api.hasdata.com"]


async def test_google_flights_gets_the_return_date_the_cabin_and_the_travellers():
    seen = []
    trip = ONE_WAY | {"return_date": "March 10th", "seating_class": "First Class"}
    found = await travel(seen, token="").search(
        "SearchRoundtripFlights", trip | {"passengers": "2"}
    )
    sent = next(r for r in seen if r.url.path == "/scrape/google/flights").url.params
    assert (sent["type"], sent["returnDate"]) == ("roundTrip", "2027-03-10")
    assert (sent["travelClass"], sent["adults"]) == ("first", "2")
    option = found.options[0]
    assert option["price"] == "$180 in total"  # Google shows the price of all travellers
    assert option["return_flight"] == "choose it on Google Flights"


async def test_a_named_airline_is_compared_by_its_whole_name():
    def google(airline):
        row = {"price": 300, "flights": [leg(airline, "JFK", "7:00", "ORD")]}
        return httpx.Response(200, json=GOOGLE | {"bestFlights": [row], "otherFlights": []})

    trip = ONE_WAY | {"airlines": "Air France"}
    for airline, count in (("Air France", 1), ("Alaska Airlines", 0)):
        both = travel([], prices=NO_PRICES, google=google(airline))
        assert len((await both.search("SearchOnewayFlight", trip)).options) == count


async def test_when_google_flights_has_no_answer_the_aviasales_search_stays():
    no_link = httpx.Response(
        200, json=GOOGLE | {"requestMetadata": {"url": "https://evil.example/"}}
    )
    for google, why in (
        (httpx.Response(403), "has no credits left this month"),
        (httpx.Response(401), "refused the key"),
        (httpx.Response(400), "did not answer"),
        (no_link, "did not answer"),
        (
            httpx.Response(200, json=GOOGLE | {"bestFlights": [], "otherFlights": None}),
            "found no flight",
        ),
    ):
        both = travel([], prices=NO_PRICES, google=google)
        found = await both.search("SearchOnewayFlight", ONE_WAY)
        first = "Aviasales has no recent price for this trip."
        assert found.note == f"{first} The live price service {why}."
        assert (found.options, found.site) == ([], "Aviasales")
        assert found.link == "https://www.aviasales.com/search/NYC0503CHI1"


async def test_with_only_the_hasdata_key_the_note_names_one_service():
    empty = httpx.Response(200, json=GOOGLE | {"bestFlights": [], "otherFlights": []})
    found = await travel([], token="", google=empty).search("SearchOnewayFlight", ONE_WAY)
    assert found.note == "The live price service found no flight."


@pytest.mark.parametrize("price", ["NaN", "Infinity", "0", "-5"])
async def test_a_price_that_is_no_price_is_skipped(price):
    text = json.dumps(GOOGLE).replace('"price": 180', f'"price": {price}')
    both = travel([], prices=NO_PRICES, google=httpx.Response(200, text=text))
    found = await both.search("SearchOnewayFlight", ONE_WAY)
    assert [o["price"] for o in found.options] == ["$1,239"]


async def test_a_date_that_cannot_be_read_asks_again_and_calls_nothing():
    seen = []
    found = await travel(seen).search("SearchOnewayFlight", ONE_WAY | {"departure_date": "soon"})
    assert found.note == "I could not read the date. Please say it like March 5th."
    assert (found.options, found.link, seen) == ([], "", [])


async def test_a_return_before_the_departure_is_refused():
    trip = ONE_WAY | {"return_date": "March 1st"}
    found = await travel([]).search("SearchRoundtripFlights", trip)
    assert found.note == "The return date is before the departure date."


async def test_a_city_with_no_airport_is_named():
    found = await travel([]).search(
        "SearchOnewayFlight", ONE_WAY | {"destination_city": "Atlantis"}
    )
    assert found.note == "I do not know an airport in Atlantis. Which city do you fly to?"


async def test_hotels_come_from_hasdata_with_https_links_only():
    seen = []
    found = await travel(seen).search(
        "SearchHotel", STAY | {"star_rating": "4", "has_wifi": "True"}
    )
    booking = "https://www.booking.com/searchresults.html?"
    plain = parse_qs(urlsplit(found.options[1]["link"]).query)
    assert found.options == [
        {
            "hotel_name": "Bahia Resort Hotel",
            "price_per_night": "$270",
            "rating": "4.3 of 5, 2,140 reviews",
            "link": "https://www.bahiahotel.com/",
            "site": "bahiahotel.com",
        },
        {"hotel_name": "The Plain Inn", "link": found.options[1]["link"], "site": "Booking.com"},
    ]
    assert found.options[1]["link"].startswith(booking)
    assert plain["ss"] == ["The Plain Inn, San Diego"]
    request = seen[0]
    assert request.headers["x-api-key"] == "hd-key"
    assert dict(request.url.params) == {
        "q": "San Diego",
        "checkInDate": "2027-03-10",
        "checkOutDate": "2027-03-13",
        "currency": "USD",
        "gl": "us",
        "hl": "en",
        "hotelClass": "4",
        "amenity[]": "hotelFreeWifi",
    }


async def test_without_a_hasdata_key_the_answer_is_a_booking_com_search():
    seen = []
    found = await travel(seen, key="").search("SearchHotel", STAY | {"number_of_rooms": "2"})
    assert (found.options, found.note, found.site, seen) == (
        [],
        "Live hotel prices are off.",
        "Booking.com",
        [],
    )
    query = parse_qs(urlsplit(found.link).query)
    assert query == {
        "ss": ["San Diego"],
        "checkin": ["2027-03-10"],
        "checkout": ["2027-03-13"],
        "no_rooms": ["2"],
    }


async def test_used_up_hasdata_credits_are_named():
    found = await travel([], hotels=httpx.Response(403)).search("SearchHotel", STAY)
    assert found.note == "The hotel price service has no credits left this month."
    assert found.link.startswith("https://www.booking.com/")


class PaidService:
    """HasData, with the time an answer takes and the time of day under control."""

    def __init__(self, *answers):
        self.answers, self.calls, self.now = list(answers), 0, 1000.0
        self.open = asyncio.Event()
        self.open.set()
        transport = httpx.MockTransport(self.answer)
        self.travel = Travel("", "hd-key", transport, lambda: TODAY, clock=lambda: self.now)

    async def answer(self, _):
        self.calls += 1
        await self.open.wait()
        a = self.answers.pop(0) if self.answers else {"properties": HOTELS}
        if isinstance(a, Exception):
            raise a
        return httpx.Response(a) if isinstance(a, int) else httpx.Response(200, json=a)

    async def search(self, **changed):
        return (await self.travel.search("SearchHotel", STAY | changed)).options


async def test_the_same_paid_search_is_paid_once_in_30_minutes():
    paid = PaidService()
    first = await paid.search()
    assert first and await paid.search() == first
    assert await paid.search(destination="san diego") and paid.calls == 1
    await paid.search(number_of_days="4")  # another search
    assert paid.calls == 2
    paid.now += 30 * 60
    assert await paid.search() == first and paid.calls == 3  # prices change


async def test_the_same_paid_search_at_the_same_time_is_paid_once():
    paid = PaidService()
    answers = await asyncio.gather(*[paid.search() for _ in range(3)])
    assert paid.calls == 1 and answers[0] and answers[0] == answers[1] == answers[2]


async def test_a_look_at_the_shared_answers_does_not_let_the_same_search_pay_twice():
    paid = PaidService()

    async def recall(search, now):
        await asyncio.sleep(0)  # the database takes some time, and has nothing

    paid.travel.recall = recall
    answers = await asyncio.gather(*[paid.search() for _ in range(3)])
    assert paid.calls == 1 and answers[0] and answers[0] == answers[1] == answers[2]


async def test_a_paid_search_goes_on_when_its_user_leaves():
    paid = PaidService()
    paid.open.clear()
    user = asyncio.create_task(paid.search())
    while not paid.calls:
        await asyncio.sleep(0)
    user.cancel()
    with pytest.raises(asyncio.CancelledError):
        await user
    paid.open.set()
    assert await paid.search() and paid.calls == 1


@pytest.mark.parametrize(
    "failure",
    [
        403,
        500,
        httpx.ConnectError("down"),
        RuntimeError("a bug"),
        {"requestMetadata": {"status": "error"}},
    ],
)
async def test_a_failed_paid_search_is_tried_again(failure):
    paid = PaidService(failure)
    with contextlib.suppress(RuntimeError):
        assert await paid.search() == []
    assert await paid.search() and paid.calls == 2


async def test_a_search_over_the_daily_limit_is_not_paid_and_says_so():
    paid, asked = PaidService(), []

    async def spend(credits):
        asked.append(credits)
        return len(asked) < 2

    paid.travel.spend = spend
    assert await paid.search() and await paid.search()  # the second one costs nothing
    over = await paid.travel.search("SearchHotel", STAY | {"destination": "Boston"})
    assert over.note == "The hotel price service has no searches left for today or this month."
    assert over.link.startswith("https://www.booking.com/") and over.options == []
    assert (asked, paid.calls) == ([10, 10], 1)


async def test_a_google_flights_search_costs_15_credits():
    asked = []

    async def spend(credits):
        asked.append(credits)
        return True

    t = travel([], token="")
    t.spend = spend
    await t.search("SearchOnewayFlight", ONE_WAY)
    assert asked == [15]


async def test_the_kept_paid_answers_have_a_limit():
    paid = PaidService()
    for n in range(60):
        await paid.search(destination=f"City {n}")
    assert len(paid.travel.paid) == 50
    await paid.search(destination="City 59")
    assert paid.calls == 60


async def test_a_stay_needs_a_check_in_date_and_nights():
    found = await travel([]).search("SearchHotel", STAY | {"number_of_days": "a few"})
    assert found.note == "Please give the check-in date, like March 10th, and the number of nights."


def test_a_safe_link_is_https_and_on_the_expected_host():
    assert safe_link("https://www.aviasales.com/search/X", "www.aviasales.com")
    assert safe_link("https://www.aviasales.com@evil.example/", "www.aviasales.com") is None
    assert safe_link("http://hotel.example/") is None
    assert safe_link("javascript:alert(1)") is None
    assert safe_link("https:///no-host") is None


# --- Each wish is checked, or the answer says that it is not ---------------------------------
def asked(seen, path):
    return [dict(r.url.params) for r in seen if r.url.path.endswith(path)]


async def test_a_cabin_skips_aviasales_whose_prices_have_no_cabin():
    seen, named = (
        [],
        json.dumps(GOOGLE).replace('"airline"', '"travelClass": "Business", "airline"'),
    )
    google = httpx.Response(200, text=named)  # HasData names the cabin of each leg
    args = ONE_WAY | {"seating_class": "Business"}
    found = await travel(seen, google=google).search("SearchOnewayFlight", args)
    assert asked(seen, "/prices_for_dates") == []
    assert asked(seen, "/google/flights")[0]["travelClass"] == "business"
    assert found.site == "Google Flights" and found.unchecked == []


async def test_a_cabin_with_no_source_gives_no_price_of_another_cabin():
    found = await travel([], key="").search(
        "SearchOnewayFlight", ONE_WAY | {"seating_class": "Business"}
    )
    assert found.options == [] and "Business" in found.note and found.site == "Aviasales"


async def test_nonstop_asks_for_direct_flights_and_drops_the_others():
    seen = []
    found = await travel(seen).search("SearchOnewayFlight", ONE_WAY | {"number_stops": "0"})
    assert asked(seen, "/prices_for_dates")[0]["direct"] == "true"
    assert [o["number_stops"] for o in found.options] == ["0"]
    found = await travel([], prices=NO_PRICES).search(
        "SearchOnewayFlight", ONE_WAY | {"number_stops": "0"}
    )
    assert [(o["airlines"], o["number_stops"]) for o in found.options] == [("Alaska", "0")]


async def test_a_flight_over_the_price_limit_is_dropped_and_the_limit_is_for_all_travellers():
    found = await travel([]).search("SearchOnewayFlight", ONE_WAY | {"max_price": "200"})
    assert [o["price"] for o in found.options] == ["$120"]
    two = ONE_WAY | {"max_price": "200", "passengers": "2"}
    found = await travel([], key="").search("SearchOnewayFlight", two)
    assert found.options == [] and "$200" in found.note


async def test_an_aviasales_price_for_two_says_that_it_is_for_one_adult():
    found = await travel([]).search("SearchOnewayFlight", ONE_WAY | {"passengers": "2"})
    assert found.options[0]["price"] == "$120 for 1 adult"


async def test_an_airline_to_avoid_is_dropped_from_both_sources():
    found = await travel([]).search("SearchOnewayFlight", ONE_WAY, {"airlines": ["Delta Airlines"]})
    assert [o["airlines"] for o in found.options] == ["United Airlines"]
    found = await travel([], prices=NO_PRICES).search(
        "SearchOnewayFlight", ONE_WAY, {"airlines": ["Delta Airlines"]}
    )
    assert [o["airlines"] for o in found.options] == ["Alaska"]  # "United, Delta" is also Delta


async def test_what_no_source_tells_is_named():
    wishes = {"refundable": "True", "wish": "a window seat; vegan meal"}
    found = await travel([]).search("SearchOnewayFlight", ONE_WAY | wishes)
    assert found.unchecked == ["refundable tickets", "a window seat", "vegan meal"]
    home = ONE_WAY | {"return_date": "March 9th", "number_stops": "0"}
    found = await travel([], prices=NO_PRICES).search("SearchRoundtripFlights", home)
    assert found.unchecked == ["the stops on the way back"]


POOL = {"type": "hotel", "amenities": ["Outdoor pool", "Free Wi-Fi"]}
GYM = {"type": "hotel", "amenities": ["Fitness center", "Breakfast ($)"]}


def rooms(*hotels):
    body = []
    for n, h in enumerate(hotels, 1):
        rate = {"lowest": f"${100 * n}", "extractedLowest": 100 * n}
        body.append(h | {"name": f"H{n}", "ratePerNight": rate})
    return httpx.Response(200, json={"properties": body})


@pytest.mark.parametrize(
    ("wish", "names", "unchecked"),
    [
        ("with a swimming pool", ["H1"], []),
        ("a gym", ["H2"], []),
        ("a pool; a gym", ["H1"], ["a gym"]),  # no hotel has both
        ("quiet", ["H1", "H2"], ["quiet"]),
        ("no pool", ["H1", "H2"], ["no pool"]),
    ],
)
async def test_a_wish_for_a_hotel_is_compared_with_its_amenities(wish, names, unchecked):
    found = await travel([], hotels=rooms(POOL, GYM)).search("SearchHotel", STAY | {"wish": wish})
    assert [o["hotel_name"] for o in found.options] == names and found.unchecked == unchecked


async def test_a_hotel_in_india_has_its_price_before_taxes():
    """From a real answer of 2026-12-17: with gl=in there is no "lowest" price."""
    rates = {"Moustache": 2311, "DoubleTree": 7839}
    body = [
        {
            "name": name,
            "type": "hotel",
            "ratePerNight": {"beforeTaxesFees": f"₹{n:,}", "extractedBeforeTaxesFees": n},
        }
        for name, n in rates.items()
    ]
    answer = httpx.Response(200, json={"properties": body})
    found = await travel([], hotels=answer, currency="INR", region="in").search(
        "SearchHotel", STAY | {"max_price": "5000"}
    )
    prices = {o["hotel_name"]: o["price_per_night"] for o in found.options}
    assert prices == {"Moustache": "₹2,311 before taxes"}


def test_a_price_limit_is_met_before_taxes_when_the_source_gives_no_other_price():
    got = checks({"max_price": "5000"}, (), [], {}, "INR", before_taxes=True)
    assert [(c.wish, c.result) for c in got] == [("a price of at most ₹5,000 before taxes", "met")]


async def test_a_hotel_price_limit_goes_to_the_service_and_is_checked():
    seen = []
    service = travel(seen, hotels=rooms(POOL, GYM, GYM))
    found = await service.search("SearchHotel", STAY | {"max_price": "200"})
    assert asked(seen, "/google/hotels")[0]["maxPrice"] == "200"
    assert [o["hotel_name"] for o in found.options] == ["H1", "H2"]
    found = await service.search("SearchHotel", STAY | {"max_price": "50", "star_rating": "5"})
    assert found.options == [] and "$50" in found.note and "5 star" in found.note


async def test_the_price_of_more_rooms_and_a_hotel_to_avoid():
    found = await travel([], hotels=rooms(POOL, GYM)).search(
        "SearchHotel", STAY | {"number_of_rooms": "2"}, {"hotel_name": ["H1"]}
    )
    assert [o["hotel_name"] for o in found.options] == ["H2"]
    assert found.unchecked == ["a price for 2 rooms"]


# --- Another try in the same turn ------------------------------------------------------------
def ticket(day, price, back=None, **more):
    home = {"return_at": f"{back}T18:00:00-05:00", "return_transfers": 0} if back else {}
    row = {"airline": "DL", "price": price, "departure_at": f"{day}T09:00:00-05:00", "link": "/t/1"}
    return row | home | more


def tickets(*rows):
    return httpx.Response(200, json={"success": True, "currency": "usd", "data": list(rows)})


async def test_the_cheapest_hotels_come_first_when_the_price_limit_was_given_up():
    """Google's order showed $330 to a user who asked for less than $40."""
    rates = {"H1": 330, "H2": None, "H3": 58, "H4": 241, "H5": 90}
    body = [
        {"name": n, "type": "hotel"}
        | ({"ratePerNight": {"lowest": f"${r}", "extractedLowest": r}} if r else {})
        for n, r in rates.items()
    ]
    service = travel([], hotels=httpx.Response(200, json={"properties": body}))
    found = await service.search("SearchHotel", STAY, cheapest=True)
    assert [o["hotel_name"] for o in found.options] == ["H3", "H5", "H4"]
    found = await service.search("SearchHotel", STAY)
    assert [o["hotel_name"] for o in found.options] == ["H1", "H2", "H3"]


async def test_other_days_are_one_free_month_search_and_each_option_has_its_day():
    seen = []
    prices = tickets(
        ticket("2027-03-20", 50), ticket("2027-03-08", 90), ticket("2027-03-04", 70, transfers=2)
    )
    service = travel(seen, prices=prices)
    found = await service.search("SearchOnewayFlight", ONE_WAY, other_days=True)
    assert [(o["departure_date"], o["price"]) for o in found.options] == [
        ("March 4th", "$70"),
        ("March 8th", "$90"),
    ]
    (call,) = asked(seen, "/prices_for_dates")
    assert call["departure_at"] == "2027-03" and asked(seen, "/google/flights") == []
    nonstop = ONE_WAY | {"number_stops": "0"}
    found = await service.search("SearchOnewayFlight", nonstop, other_days=True)
    assert [o["departure_date"] for o in found.options] == ["March 8th"]


async def test_other_days_at_the_end_of_a_month_ask_for_both_months_and_no_past_day():
    seen = []
    late = ONE_WAY | {"departure_date": "March 30th"}
    await travel(seen, prices=tickets()).search("SearchOnewayFlight", late, other_days=True)
    assert [c["departure_at"] for c in asked(seen, "/prices_for_dates")] == ["2027-03", "2027-04"]
    soon = ONE_WAY | {"departure_date": "tomorrow"}  # today is December 15th
    prices = tickets(ticket("2026-12-14", 10), ticket("2026-12-17", 80))
    found = await travel([], prices=prices).search("SearchOnewayFlight", soon, other_days=True)
    assert [o["departure_date"] for o in found.options] == ["December 17th"]


async def test_other_days_of_a_round_trip_move_both_days():
    trip = ONE_WAY | {"return_date": "March 9th"}
    prices = tickets(
        ticket("2027-03-06", 150, "2027-03-10"), ticket("2027-03-05", 90, "2027-03-25")
    )
    found = await travel([], prices=prices).search("SearchRoundtripFlights", trip, other_days=True)
    assert [(o["departure_date"], o["return_date"]) for o in found.options] == [
        ("March 6th", "March 10th")
    ]


async def test_another_try_pays_nothing_new_but_reads_the_answer_that_was_paid():
    seen = []
    service = travel(seen, prices=NO_PRICES)
    strict = ONE_WAY | {"max_price": "100"}
    found = await service.search("SearchOnewayFlight", strict)
    assert found.options == [] and found.answered
    found = await service.search("SearchOnewayFlight", ONE_WAY, free=True)
    assert len(found.options) == 2 and len(asked(seen, "/google/flights")) == 1
    seen.clear()
    found = await travel(seen, prices=NO_PRICES).search("SearchOnewayFlight", ONE_WAY, free=True)
    assert found.options == [] and asked(seen, "/google/flights") == []


async def test_another_try_reads_the_answer_that_another_server_paid():
    seen, shared = [], {}

    async def recall(search, now):
        return shared.get(search)

    async def remember(search, body):
        shared[search] = body

    one, two = (travel(seen, token="", recall=recall, remember=remember) for _ in range(2))
    paid = await one.search("SearchOnewayFlight", ONE_WAY)
    calls = len(asked(seen, "/google/flights"))
    free = await two.search("SearchOnewayFlight", ONE_WAY, free=True)
    assert free.offers == paid.offers != [] and free.credits == 0  # also the time of the price
    assert len(asked(seen, "/google/flights")) == calls


async def test_a_service_that_failed_is_no_answer():
    broken = httpx.Response(500)
    found = await travel([], prices=broken, google=broken).search("SearchOnewayFlight", ONE_WAY)
    assert not found.answered
    assert not (await travel([], hotels=broken).search("SearchHotel", STAY)).answered
    empty = httpx.Response(200, json={"properties": []})
    assert (await travel([], hotels=empty).search("SearchHotel", STAY)).answered


def test_each_wish_is_met_not_met_or_not_checked():
    asked = {"origin_city": "Delhi", "departure_date": "March 5th", "max_price": "6000"}
    asked |= {"number_stops": "0", "airlines": "IndiGo", "seating_class": "Business"}
    asked |= {"passengers": "two", "refundable": "True", "wish": "with wifi; quiet"}
    unchecked = ["refundable tickets", "quiet", "the stops on the way back"]
    got = checks(asked, ("airlines", "other_days"), unchecked, {"airlines": ["Delta"]}, "INR")
    assert {c.wish: c.result for c in got} == {
        "a price of at most \u20b96,000": "met",
        "nonstop": "met",
        "IndiGo": "not met",
        "Business class": "met",
        "seats for 2 travellers": "met",
        "refundable tickets": "not checked",
        "with wifi": "met",
        "quiet": "not checked",
        "the stops on the way back": "not checked",
        "a flight on March 5th": "not met",
        "not Delta": "met",
    }


def test_what_the_user_left_open_is_no_wish():
    open_ = {"airlines": "dontcare", "refundable": "False", "passengers": "1"}
    assert checks(open_, (), [], {}, "INR") == []


async def test_an_aviasales_price_does_not_check_the_seats_and_a_google_price_does():
    two = ONE_WAY | {"passengers": "2"}
    assert (
        "seats for 2 travellers" in (await travel([]).search("SearchOnewayFlight", two)).unchecked
    )
    live = await travel([], prices=NO_PRICES).search("SearchOnewayFlight", two)
    assert live.options and "seats for 2 travellers" not in live.unchecked


async def test_a_flight_in_another_cabin_than_the_one_asked_is_dropped():
    def flight(price, cabin):
        return {"price": price, "flights": [leg("Alaska", "JFK", "7:00", "ORD") | cabin]}

    flights = [flight(100, {"travelClass": "Economy"}), flight(900, {"travelClass": "Business"})]
    google = httpx.Response(200, json=GOOGLE | {"bestFlights": flights, "otherFlights": []})
    args = ONE_WAY | {"seating_class": "Business"}
    found = await travel([], google=google).search("SearchOnewayFlight", args)
    assert [o["price"] for o in found.options] == ["$900"]


async def test_a_hotel_with_other_stars_than_the_ones_asked_is_dropped():
    rows = [{"name": "Three", "extractedHotelClass": 3}, {"name": "Four", "extractedHotelClass": 4}]
    hotels = httpx.Response(200, json={"properties": rows})
    found = await travel([], hotels=hotels).search("SearchHotel", STAY | {"star_rating": "4"})
    assert [o["hotel_name"] for o in found.options] == ["Four"]


async def test_a_cabin_that_the_source_does_not_name_is_not_checked():
    flights = [{"price": 900, "flights": [leg("Alaska", "JFK", "7:00", "ORD")]}]
    google = httpx.Response(200, json=GOOGLE | {"bestFlights": flights, "otherFlights": []})
    args = ONE_WAY | {"seating_class": "Business"}
    found = await travel([], google=google).search("SearchOnewayFlight", args)
    assert (len(found.options), found.unchecked) == (1, ["Business class"])
    flights[0]["flights"][0]["travelClass"] = "Business"
    google = httpx.Response(200, json=GOOGLE | {"bestFlights": flights, "otherFlights": []})
    found = await travel([], google=google).search("SearchOnewayFlight", args)
    assert (len(found.options), found.unchecked) == (1, [])


async def test_stars_that_the_source_does_not_name_are_not_checked():
    rows = [{"name": "Four", "extractedHotelClass": 4}, {"name": "No class given"}]
    for shown, unchecked in ((rows, ["4 stars"]), (rows[:1], [])):
        hotels = httpx.Response(200, json={"properties": shown})
        found = await travel([], hotels=hotels).search("SearchHotel", STAY | {"star_rating": "4"})
        assert (len(found.options), found.unchecked) == (len(shown), unchecked)


async def test_wifi_is_met_only_when_each_hotel_shown_lists_it():
    rows = [{"name": "A", "amenities": ["Free Wi-Fi"]}, {"name": "B", "amenities": ["Pool"]}]
    for shown, unchecked in ((rows, ["Wi-Fi"]), (rows[:1], [])):
        hotels = httpx.Response(200, json={"properties": shown})
        found = await travel([], hotels=hotels).search("SearchHotel", STAY | {"has_wifi": "True"})
        assert (len(found.options), found.unchecked) == (len(shown), unchecked)


async def test_a_month_scan_gives_the_lowest_price_of_each_day_in_one_free_call():
    rows = [
        ticket("2027-03-05", 90, airline="UA"),
        ticket("2027-03-05", 70, transfers=1),
        ticket("2027-03-07", 60),
        ticket("2027-04-01", 10),  # another month
        ticket("2027-03-09", 0.5) | {"departure_at": "soon"},
    ]
    seen, prices = [], httpx.Response(200, json={"data": rows})
    t = travel(seen, prices=prices)
    scan = await t.scan_dates("New York", "Chicago", "2027-03")
    assert {day: fare.price for day, fare in scan.fares.items()} == {
        "2027-03-05": 70,
        "2027-03-07": 60,
    }
    assert scan.route == ("NYC", "CHI")
    asked = [dict(r.url.params) for r in seen if r.url.path.endswith("prices_for_dates")]
    assert [(a["departure_at"], a["one_way"], a["limit"]) for a in asked] == [
        ("2027-03", "true", "1000")
    ]
    nonstop = await t.scan_dates("New York", "Chicago", "2027-03", 0, ("Delta Air Lines",))
    assert {day: fare.price for day, fare in nonstop.fares.items()} == {"2027-03-05": 90}
    assert not any(r.url.host == "api.hasdata.com" for r in seen)


@pytest.mark.parametrize(
    ("setup", "origin", "note"),
    [
        ({"token": ""}, "New York", "Live flight prices are off."),
        ({"prices": httpx.Response(500)}, "New York", "The flight price service did not answer."),
        ({}, "Atlantis", "I do not know an airport in Atlantis. Which city do you leave from?"),
    ],
)
async def test_a_scan_with_no_prices_says_why(setup, origin, note):
    scan = await travel([], **setup).scan_dates(origin, "Chicago", "2027-03")
    assert (scan.fares, scan.note) == ({}, note)


async def test_a_lowest_rating_removes_the_hotels_below_it_and_those_with_none():
    found = await travel([]).search("SearchHotel", STAY | {"min_rating": "4.5"})
    assert not found.options
    found = await travel([]).search("SearchHotel", STAY | {"min_rating": "4.2"})
    assert [o["hotel_name"] for o in found.options] == ["Bahia Resort Hotel"]

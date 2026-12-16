from datetime import date
from urllib.parse import parse_qs, urlsplit

import httpx

from agent.travel import Travel, safe_link

TODAY = date(2026, 12, 15)
PLACES = {
    "New York": [{"type": "city", "code": "NYC"}],
    "Chicago": [{"type": "city", "code": "CHI"}],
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
ONE_WAY = {"origin_city": "New York", "destination_city": "Chicago", "departure_date": "March 5th"}
STAY = {"destination": "San Diego", "check_in_date": "March 10th", "number_of_days": "3"}


def travel(seen, token="tp-token", key="hd-key", prices=None, hotels=None):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        url = request.url
        if url.host == "autocomplete.travelpayouts.com":
            return httpx.Response(200, json=PLACES.get(url.params["term"], []))
        if url.path == "/data/en/airlines.json":
            return httpx.Response(200, json=AIRLINES)
        if url.path == "/aviasales/v3/prices_for_dates":
            return prices or httpx.Response(
                200, json={"success": True, "currency": "usd", "data": TICKETS}
            )
        if url.host == "api.hasdata.com":
            return hotels or httpx.Response(200, json={"status": "ok", "properties": HOTELS})
        return httpx.Response(404)

    return Travel(token, key, transport=httpx.MockTransport(handler), today=lambda: TODAY)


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
            "price": "120 USD",
            "link": "https://www.aviasales.com/search/NYC0503CHI1?t=UA1",
            "site": "Aviasales",
        },
        {
            "airlines": "Delta Air Lines",
            "outbound_departure_time": "18:40",
            "number_stops": "1",
            "price": "1,450 USD",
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
        "sorting": "price",
        "limit": "30",
    }
    assert found.link == "https://www.aviasales.com/search/NYC0503CHI1"


async def test_a_round_trip_sends_the_return_date_and_the_link_has_both_dates():
    seen = []
    trip = ONE_WAY | {"return_date": "March 10th", "passengers": "two"}
    found = await travel(seen, token="").search("SearchRoundtripFlights", trip)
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
    found = await travel([]).search("SearchOnewayFlight", ONE_WAY | {"airlines": "Alaska Airlines"})
    assert found.note == "Aviasales has no recent Alaska Airlines price for this trip."


async def test_a_failed_price_call_gives_the_search_link_and_says_why():
    found = await travel([], prices=httpx.Response(500)).search("SearchOnewayFlight", ONE_WAY)
    assert found.options == []
    assert found.note == "The flight price service did not answer."
    assert found.link == "https://www.aviasales.com/search/NYC0503CHI1"


async def test_a_refused_token_is_named():
    refused = httpx.Response(401, text="Unauthorized")  # as the API sends it
    found = await travel([], prices=refused).search("SearchOnewayFlight", ONE_WAY)
    assert found.note == "The flight price service refused the token."
    assert found.link == "https://www.aviasales.com/search/NYC0503CHI1"


async def test_no_recent_price_still_gives_the_search_link():
    empty = httpx.Response(200, json={"success": True, "data": []})
    found = await travel([], prices=empty).search("SearchOnewayFlight", ONE_WAY)
    assert found.note == "Aviasales has no recent price for this trip."
    assert found.link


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
    assert found.note == "I do not know an airport in Atlantis."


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


async def test_a_stay_needs_a_check_in_date_and_nights():
    found = await travel([]).search("SearchHotel", STAY | {"number_of_days": "a few"})
    assert found.note == "Please give the check-in date, like March 10th, and the number of nights."


def test_a_safe_link_is_https_and_on_the_expected_host():
    assert safe_link("https://www.aviasales.com/search/X", "www.aviasales.com")
    assert safe_link("https://www.aviasales.com@evil.example/", "www.aviasales.com") is None
    assert safe_link("http://hotel.example/") is None
    assert safe_link("javascript:alert(1)") is None
    assert safe_link("https:///no-host") is None

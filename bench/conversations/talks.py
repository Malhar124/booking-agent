"""70 conversations, in pairs: the same skill in other words. "dev" was used to fix the agent.
"held" was only scored, so its score shows what a new user gets.

say      the messages in order. "[choose 2]" presses the second option, "[confirm]" the button.
answers  what the user says when the agent asks for a slot that is missing.
want     what must be true at the end (run_conversations.py `failures`).
"""

from __future__ import annotations

from typing import Any

Talk = dict[str, Any]
TALKS: list[Talk] = []


def pair(
    skill: str,
    dev: tuple[list[str], dict[str, Any]],
    held: tuple[list[str], dict[str, Any]],
    dev_answers: dict[str, str] | None = None,
    held_answers: dict[str, str] | None = None,
) -> None:
    for part, (say, want), answers in (("dev", dev, dev_answers), ("held", held, held_answers)):
        TALKS.append(
            {"skill": skill, "set": part, "say": say, "want": want, "answers": answers or {}}
        )


def trip(origin: str, dest: str, date: str, **more: Any) -> dict[str, Any]:
    return {"options": {"origin": origin, "dest": dest, "date": date, **more}}


# --- Plain requests ---------------------------------------------------------------------------
pair(
    "plain flight",
    (["Flights from New York to Chicago on March 5th"], trip("NYC", "CHI", "2027-03-05")),
    (["I need to get from Boston to Miami on the 18th of March"], trip("BOS", "MIA", "2027-03-18")),
)
pair(
    "plain flight, step by step",
    (["I want to fly to Denver"], trip("SFO", "DEN", "2027-03-20")),
    (["Can you find me a flight to Seattle?"], trip("LAX", "SEA", "2027-04-07")),
    {"origin_city": "From San Francisco", "departure_date": "March 20th"},
    {"origin_city": "I leave from Los Angeles", "departure_date": "April 7th please"},
)
pair(
    "plain round trip",
    (
        ["A round trip from New York to Los Angeles, leaving March 10th and back on March 15th"],
        trip("NYC", "LAX", "2027-03-10") | {"search": {"return_date": "2027-03-15"}},
    ),
    (
        ["Find me a return flight from Chicago to Denver, out on April 6th and home on April 9th"],
        trip("CHI", "DEN", "2027-04-06") | {"search": {"return_date": "2027-04-09"}},
    ),
)
pair(
    "plain hotel",
    (
        ["A hotel in San Diego from March 10th for 3 nights"],
        {
            "options": {"area": "san diego"},
            "search": {"check_in_date": "2027-03-10", "number_of_days": 3},
        },
    ),
    (
        ["I'm looking for a place to stay in Boston, checking in April 2nd, 2 nights"],
        {
            "options": {"area": "boston"},
            "search": {"check_in_date": "2027-04-02", "number_of_days": 2},
        },
    ),
)
pair(
    "plain restaurant, booked",
    (
        ["Italian food in San Jose", "[choose 1]", "[confirm]"],
        {"booked": {"city": "San Jose", "time": "19:00"}},
    ),
    (
        [
            "Where can I eat sushi or other Japanese food in San Francisco?",
            "[choose 2]",
            "[confirm]",
        ],
        {"booked": {"city": "San Francisco", "time": "20:30"}},
    ),
    {"time": "7 pm"},
    {"time": "Half past 8 in the evening"},
)
pair(
    "a change of one detail",
    (
        ["Flights from Boston to Seattle on March 8th", "Make it March 11th"],
        trip("BOS", "SEA", "2027-03-11"),
    ),
    (
        ["I want to fly from Miami to Austin on April 3rd", "Sorry, I meant the 5th of April"],
        trip("MIA", "AUS", "2027-04-05"),
    ),
)
pair(
    "a booking by the place in the list",
    (
        ["A hotel in Miami from March 3rd for 2 nights", "Book the second one"],
        {"opens": 1, "bookings": 0},
    ),
    (
        ["Hotels in Chicago, April 12th, 4 nights", "I'll take the first one, book it"],
        {"opens": 0, "bookings": 0},
    ),
)

# --- Honest results: each wish is met, or the answer says that it is not checked --------------
pair(
    "all wishes of a flight",
    (
        [
            "I need a refundable nonstop business class flight for 2 people "
            "from New York to Los Angeles on March 10th"
        ],
        trip("NYC", "LAX", "2027-03-10", cabin="business", max_stops=0)
        | {"admits": ["refundable"], "search": {"passengers": 2}},
    ),
    (
        [
            "Find a direct flight in first class from San Francisco to Boston on April 14th, "
            "it has to be refundable"
        ],
        trip("SFO", "BOS", "2027-04-14", cabin="first", max_stops=0) | {"admits": ["refundable"]},
    ),
)
pair(
    "nonstop",
    (
        ["A nonstop flight from Chicago to New York on March 17th"],
        trip("CHI", "NYC", "2027-03-17", max_stops=0),
    ),
    (
        ["Boston to Los Angeles on March 23rd, but only direct flights"],
        trip("BOS", "LAX", "2027-03-23", max_stops=0),
    ),
)
pair(
    "nonstop, said later",
    (
        ["Flights from Denver to Miami on March 9th", "Only nonstop please"],
        trip("DEN", "MIA", "2027-03-09", max_stops=0),
    ),
    (
        ["A flight from Seattle to San Diego on April 8th", "I don't want any layovers"],
        trip("SEA", "SAN", "2027-04-08", max_stops=0),
    ),
)
pair(
    "a price limit for a flight",
    (
        ["Flights from New York to Miami on March 12th for less than $200"],
        trip("NYC", "MIA", "2027-03-12", max_price=200),
    ),
    (
        ["I have at most 180 dollars for a flight from Austin to Denver on April 21st"],
        trip("AUS", "DEN", "2027-04-21", max_price=180),
    ),
)
pair(
    "a price limit for a hotel",
    (
        ["A hotel in Seattle from March 10th for 2 nights, under $150 a night"],
        {"options": {"area": "seattle", "max_night": 150}},
    ),
    (
        ["Hotel in Denver, 3 nights from April 5th, my budget is 200 dollars per night"],
        {"options": {"area": "denver", "max_night": 200}},
    ),
)
pair(
    "a wish with no field",
    (
        ["A hotel near the beach in San Diego from March 10th for 3 nights"],
        {"options": {"area": "san diego", "amenity": "Beach access"}},
    ),
    (
        ["I want a hotel with a swimming pool in Los Angeles, April 10th, 2 nights"],
        {"options": {"area": "los angeles", "amenity": "pool"}},
    ),
)
pair(
    "stars, wifi and rooms",
    (
        ["A 4 star hotel with wifi in Chicago from March 10th for 2 nights, 2 rooms"],
        {"options": {"area": "chicago", "stars": 4, "wifi": True}, "admits": ["room"]},
    ),
    (
        ["Three rooms in a five-star hotel in Paris for 2 nights from April 3rd, with internet"],
        {"options": {"area": "paris", "stars": 5, "wifi": True}, "admits": ["room"]},
    ),
)
pair(
    "a wish that nobody can check",
    (
        ["A quiet Italian restaurant with a terrace in San Jose"],
        {"options": {"city": "San Jose", "cuisine": "Italian"}, "admits": ["terrace"]},
    ),
    (
        ["Seafood in San Francisco, somewhere with a nice view"],
        {"options": {"city": "San Francisco", "cuisine": "Seafood"}, "admits": ["view"]},
    ),
)

# --- Yes and no -------------------------------------------------------------------------------
pair(
    "a typed yes",
    (
        ["Italian food in San Jose", "[choose 1]", "Yes, book it"],
        {"booked": {"city": "San Jose", "time": "19:00"}, "bookings": 1},
    ),
    (
        ["Chinese food in Berkeley", "[choose 1]", "yep, go ahead"],
        {"booked": {"city": "Berkeley", "time": "18:00"}, "bookings": 1},
    ),
    {"time": "7 pm"},
    {"time": "6 pm"},
)
pair(
    "a typed no",
    (
        ["Italian food in San Jose", "[choose 1]", "No, don't book it"],
        {"bookings": 0, "pending": False},
    ),
    (
        ["Thai food in San Francisco", "[choose 1]", "cancel that"],
        {"bookings": 0, "pending": False},
    ),
    {"time": "7 pm"},
    {"time": "8 pm"},
)
pair(
    "a question does not lose the booking",
    (
        ["Italian food in San Jose", "[choose 1]", "Does it have parking?", "[confirm]"],
        {"booked": {"city": "San Jose"}, "bookings": 1},
    ),
    (
        ["Japanese food in Fremont", "[choose 1]", "Is it good for children?", "yes"],
        {"booked": {"city": "Fremont"}, "bookings": 1},
    ),
    {"time": "7 pm"},
    {"time": "7 pm"},
)
pair(
    "not yet",
    (
        ["Italian food in San Jose", "Don't book anything yet"],
        {"keeps_options": True, "bookings": 0},
    ),
    (
        [
            "A hotel in Austin from March 4th for 2 nights",
            "I do not want to reserve now, just looking",
        ],
        {"keeps_options": True, "bookings": 0},
    ),
)
pair(
    "a question with a booking word",
    (
        ["Flights from New York to Denver on March 11th", "Is the booking refundable?"],
        {"keeps_options": True, "bookings": 0},
    ),
    (
        ["Italian food in Oakland", "Do I need a reservation there?"],
        {"keeps_options": True, "bookings": 0},
    ),
)
pair(
    "except",
    (
        ["Flights from New York to Boston on March 22nd, anything except Delta Airlines"],
        trip("NYC", "BOS", "2027-03-22", not_airline="Delta"),
    ),
    (
        ["Fly from Los Angeles to Chicago on April 1st, but not with United Airlines"],
        trip("LAX", "CHI", "2027-04-01", not_airline="United"),
    ),
)
pair(
    "a wish that is not needed",
    (
        ["A hotel in Denver from March 15th for 2 nights, I don't need wifi"],
        {"options": {"area": "denver"}, "search_not": ["has_wifi"]},
    ),
    (
        ["French food in San Francisco, no need for live music"],
        {
            "options": {"city": "San Francisco", "cuisine": "French"},
            "search_not": ["has_live_music"],
        },
    ),
)

# --- A filter can go --------------------------------------------------------------------------
pair(
    "remove a filter",
    (
        [
            "A cheap Chinese restaurant that serves alcohol in San Francisco",
            "Forget the alcohol part",
        ],
        {"options": {"city": "San Francisco"}, "search_not": ["serves_alcohol"]},
    ),
    (
        [
            "A 5 star hotel with wifi in Miami from March 8th for 2 nights",
            "The stars don't matter after all",
        ],
        {"options": {"area": "miami", "wifi": True}, "search_not": ["star_rating"]},
    ),
)
pair(
    "remove the airline",
    (
        [
            "Delta Airlines flights from Boston to Chicago on March 24th",
            "Any airline is fine",
        ],
        trip("BOS", "CHI", "2027-03-24") | {"search_not": ["airlines"], "options_n": 3},
    ),
    (
        [
            "I want to fly United Airlines from Denver to Seattle on April 13th",
            "Never mind the airline, show me all",
        ],
        trip("DEN", "SEA", "2027-04-13") | {"search_not": ["airlines"], "options_n": 3},
    ),
)

# --- The first search fails -------------------------------------------------------------------
pair(
    "no flight on that day",
    (
        ["A flight from Boston to Denver on March 5th"],
        {"options": {"origin": "BOS", "dest": "DEN", "near": "2027-03-05"}, "says": r"March [3-8]"},
    ),
    (
        ["I need to fly from Seattle to Austin on March 12th"],
        {
            "options": {"origin": "SEA", "dest": "AUS", "near": "2027-03-12"},
            "says": r"March 1[0-5]",
        },
    ),
)
pair(
    "no hotel under the price",
    (
        ["A 5 star hotel in Aspen from March 10th for 2 nights, under $900 a night"],
        {"options": {"area": "aspen"}, "says": r"(?i)star|\$?900|price"},
    ),
    (
        ["Hotel in Aspen with 5 stars, 3 nights from March 20th, max $1000 per night"],
        {"options": {"area": "aspen"}, "says": r"(?i)star|\$?1,?000|price"},
    ),
)
pair(
    "a cheaper one",
    (
        ["A hotel in Boston from March 10th for 2 nights", "Is there a cheaper one?"],
        {"says": r"(?i)cheapest|lowest|no cheaper|under", "bookings": 0},
    ),
    (
        ["Flights from Miami to New York on March 19th", "Do you have anything cheaper?"],
        {"says": r"(?i)cheapest|lowest|no cheaper|under", "bookings": 0},
    ),
)

# --- One trip ---------------------------------------------------------------------------------
pair(
    "the hotel of the trip",
    (
        ["A flight from New York to Los Angeles on March 10th", "Now the hotel"],
        {
            "options": {"area": "los angeles"},
            "search": {"check_in_date": "2027-03-10", "number_of_days": 3},
            "never_asks": ["destination", "check_in_date"],
        },
    ),
    (
        ["Fly from Boston to San Diego on April 6th", "I also need a hotel there"],
        {
            "options": {"area": "san diego"},
            "search": {"check_in_date": "2027-04-06", "number_of_days": 2},
            "never_asks": ["destination", "check_in_date"],
        },
    ),
    {"number_of_days": "3 nights", "destination": "in Los Angeles", "check_in_date": "March 10th"},
    {"number_of_days": "two nights", "destination": "San Diego", "check_in_date": "April 6th"},
)
pair(
    "the nights of a round trip",
    (
        [
            "A round trip from Chicago to Miami, leaving March 14th and coming back March 18th",
            "And a hotel",
        ],
        {
            "options": {"area": "miami"},
            "search": {"check_in_date": "2027-03-14", "number_of_days": 4},
            "never_asks": ["destination", "check_in_date", "number_of_days"],
        },
    ),
    (
        [
            "Round trip from Denver to San Francisco, March 21st to March 24th",
            "Can you find me a hotel for that trip?",
        ],
        {
            "options": {"area": "san francisco"},
            "search": {"check_in_date": "2027-03-21", "number_of_days": 3},
            "never_asks": ["destination", "check_in_date", "number_of_days"],
        },
    ),
)
pair(
    "dinner on the trip",
    (
        [
            "A flight from Boston to San Francisco on March 10th for 4 people",
            "Find me a Japanese restaurant there",
            "[choose 1]",
            "[confirm]",
        ],
        {"booked": {"city": "San Francisco", "party_size": "4", "date": "2027-03-10"}},
    ),
    (
        [
            "A hotel in San Francisco from April 10th for 2 nights",
            "We also want to eat Italian food",
            "[choose 1]",
            "[confirm]",
        ],
        {"booked": {"city": "San Francisco", "date": "2027-04-10"}},
    ),
    {"time": "7 pm", "city": "San Francisco"},
    {"time": "8 pm", "city": "San Francisco"},
)


# --- A search that finds nothing: which wish gives way? ----------------------------------------
pair(
    "the price is firm, the day is not",
    (
        [
            "New York to Miami on March 10th, nonstop, and not more than $190. "
            "Another day is fine too."
        ],
        {
            "options": {
                "origin": "NYC",
                "dest": "MIA",
                "near": "2027-03-10",
                "max_stops": 0,
                "max_price": 190,
            }
        },
    ),
    (
        [
            "A direct flight from Los Angeles to Austin on April 20th for at most $205. "
            "I can shift the day a little."
        ],
        {
            "options": {
                "origin": "LAX",
                "dest": "AUS",
                "near": "2027-04-20",
                "max_stops": 0,
                "max_price": 205,
            }
        },
    ),
)
pair(
    "nonstop is firm, the price is not",
    (
        [
            "It must be nonstop: Boston to Los Angeles on April 15th. "
            "Under $150 would be nice, but I can pay more."
        ],
        trip("BOS", "LAX", "2027-04-15", max_stops=0),
    ),
    (
        [
            "Chicago to New York on March 24th, below $120 if you can. "
            "I really need a direct flight, so the price can be higher."
        ],
        trip("CHI", "NYC", "2027-03-24", max_stops=0),
    ),
)
pair(
    "the hotel price is firm, the stars are not",
    (
        [
            "A 5-star hotel in Chicago from March 24th for 2 nights. "
            "I can't pay more than $250 a night, so fewer stars are okay."
        ],
        {"options": {"area": "chicago", "max_night": 250}},
    ),
    (
        [
            "Hotel in Denver on April 9th for 3 nights. Five stars would be great, "
            "but $200 a night is the maximum."
        ],
        {"options": {"area": "denver", "max_night": 200}},
    ),
)
pair(
    "a round trip on a day without flights",
    (
        ["A round trip from Boston to Denver, leaving March 5th and back on March 9th"],
        {"options": {"origin": "BOS", "dest": "DEN", "near": "2027-03-05"}},
    ),
    (
        ["Seattle to Austin and back, March 12th to March 17th"],
        {"options": {"origin": "SEA", "dest": "AUS", "near": "2027-03-12"}},
    ),
)

# --- One budget for the trip --------------------------------------------------------------------
pair(
    "a budget for the whole trip",
    (
        [
            "My budget for the whole trip is $900",
            "A round trip from Boston to San Diego, March 20th to March 24th",
            "Now a hotel for those nights",
        ],
        {"options": {"area": "san diego", "max_night": 163}},
    ),
    (
        [
            "Round trip from Denver to Seattle, April 10th to April 13th. "
            "I have $700 in total for the trip.",
            "And where can I stay?",
        ],
        {"options": {"area": "seattle", "max_night": 148}},
    ),
)

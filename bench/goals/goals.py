"""50 goals of a user, each with a fixed date (world.TODAY) and recorded prices (world.py).

35 are "dev": use them to build. 15 are "held": only score them, at the end of a phase.

say      the messages in order. The last answer counts.
answers  what the user says when the system asks for a field. A question with no answer here is a
         failure: the goal already says it.
want     what must be true of the answer. score.py checks it against the world:
         flight  from, to, first and last day to leave, nights (None: one way), max_stops,
                 not_airline, max_fare (all people), cheap (1.05: the best free price, or 5% more)
         hotel   city, stars (at least), wifi, amenity, max_night, min_rating, day, nights
         people, total_max (flights of all people, and the hotel before taxes)
words    "own", or "other": the same goal in the words of another writer (other_words.json, from
         gemini-3.5-flash on 2026-12-17, compared by hand). The author of the goals also wrote the
         rules that read them, so "own" alone is too kind.
asks     the only field that may be asked for
no_plan  no answer can meet the goal: the words, one of which must be in what the system admits
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

Goal = dict[str, Any]
GOALS: list[Goal] = []


def goal(
    id: str, say: str | list[str], want: dict[str, Any], held: bool = False, **more: Any
) -> None:
    GOALS.append(
        {
            "id": id,
            "group": id.rsplit("-", 1)[0],
            "set": "held" if held else "dev",
            "words": "own",
            "say": [say] if isinstance(say, str) else say,
            "answers": {},
            "want": {"people": 1} | want,
        }
        | more
    )


def fly(
    origin: str, dest: str, first: str, last: str = "", nights: int | None = None, **more: Any
) -> Any:
    ends = {"from": origin, "to": dest, "first": first, "last": last or first, "nights": nights}
    return {"flight": ends | more}


def stay(city: str, **more: Any) -> Any:
    """With a flight, the day and the nights are those of the trip."""
    return {"hotel": {"city": city} | more}


JAN, FEB, MAR = (
    ("2027-01-01", "2027-01-31"),
    ("2027-02-01", "2027-02-28"),
    ("2027-03-01", "2027-03-31"),
)

# --- A simple flight ----------------------------------------------------------------------------
goal("flight-01", "Flights from Delhi to Goa on January 14th", fly("DEL", "GOI", "2027-01-14"))
goal(
    "flight-02",
    "I need a nonstop flight from Mumbai to Goa on 20 January for 2 people",
    fly("BOM", "GOI", "2027-01-20", max_stops=0) | {"people": 2},
)
goal(
    "flight-03",
    "Cheapest flight from Bangalore to Delhi on February 5th",
    fly("BLR", "DEL", "2027-02-05"),
)
goal(
    "flight-04",
    "Delhi to Varanasi on 22 January, but not IndiGo",
    fly("DEL", "VNS", "2027-01-22", not_airline="IndiGo"),
)
goal(
    "flight-05",
    "One way from Calcutta to Delhi on January 18th, under ₹9,500",
    fly("CCU", "DEL", "2027-01-18", max_fare=9500),
)
goal(
    "flight-06",
    "Round trip from Delhi to Goa, leaving January 12th and back on January 17th",
    fly("DEL", "GOI", "2027-01-12", nights=5),
)
goal(
    "flight-07",
    "fly me from Chennai to New Delhi on 9 Feb, three adults",
    fly("MAA", "DEL", "2027-02-09") | {"people": 3},
)
goal(
    "flight-08",
    "Is there a direct flight from Bombay to Goa on the 25th of January? There are 4 of us",
    fly("BOM", "GOI", "2027-01-25", max_stops=0) | {"people": 4},
    held=True,
)
goal(
    "flight-09",
    "Delhi to Srinagar on 15 January, return 19 January",
    fly("DEL", "SXR", "2027-01-15", nights=4),
    held=True,
)
goal(
    "flight-10",
    "Get me from Pune to Delhi on Feb 12th for less than 10k",
    fly("PNQ", "DEL", "2027-02-12", max_fare=10000),
    held=True,
)

# --- A hotel only -------------------------------------------------------------------------------
goal(
    "hotel-01",
    "A hotel in Goa from January 14th for 3 nights",
    stay("GOI", day="2027-01-14", nights=3),
)
goal(
    "hotel-02",
    "4 star hotel in Goa, 20 to 23 January, under ₹6,000 a night",
    stay("GOI", day="2027-01-20", nights=3, stars=4, max_night=6000),
)
goal(
    "hotel-03",
    "Somewhere to stay in Varanasi from 5 February for 2 nights, with wifi",
    stay("VNS", day="2027-02-05", nights=2, wifi=True),
)
goal(
    "hotel-04",
    "Hotel in Jaipur with a pool, check-in January 22nd, 2 nights",
    stay("JAI", day="2027-01-22", nights=2, amenity="pool"),
)
goal(
    "hotel-05",
    "Goa hotel near the beach, 1 February to 5 February, at most 5000 per night",
    stay("GOI", day="2027-02-01", nights=4, amenity="beach", max_night=5000),
)
goal(
    "hotel-06",
    "I need a hotel in Udaipur for 3 nights from March 6th, rated 4 or better",
    stay("UDR", day="2027-03-06", nights=3, min_rating=4.0),
)
goal(
    "hotel-07",
    "Beach hotel in Goa from the 8th of February for 4 nights, max ₹7,500 a night",
    stay("GOI", day="2027-02-08", nights=4, amenity="beach", max_night=7500),
    held=True,
)
goal(
    "hotel-08",
    "Stay in Kochi, 12 to 14 March, 5 star please",
    stay("COK", day="2027-03-12", nights=2, stars=5),
    held=True,
)

# --- Flight and hotel with a budget --------------------------------------------------------------
goal(
    "trip-01",
    "Delhi to Goa, 2 people, 3 nights in January, under ₹45,000 total, hotel near the beach",
    fly("DEL", "GOI", *JAN, nights=3)
    | stay("GOI", amenity="beach")
    | {"people": 2, "total_max": 45000},
)
goal(
    "trip-02",
    "Mumbai to Goa for 2 people, January 14 to 17, flight and hotel under ₹30,000 in total",
    fly("BOM", "GOI", "2027-01-14", nights=3) | stay("GOI") | {"people": 2, "total_max": 30000},
)
goal(
    "trip-03",
    "A trip from Delhi to Varanasi for 1 person, 2 nights from 21 January with a hotel, "
    "total budget ₹25,000",
    fly("DEL", "VNS", "2027-01-21", nights=2) | stay("VNS") | {"total_max": 25000},
)
goal(
    "trip-04",
    "Bangalore to Goa, 4 people, 3 nights from February 12th, flights and hotel under 60k",
    fly("BLR", "GOI", "2027-02-12", nights=3) | stay("GOI") | {"people": 4, "total_max": 60000},
)
goal(
    "trip-05",
    "Plan a trip from Mumbai to Goa for two, 4 nights in February, nonstop flights and a hotel, "
    "max ₹35,000 for everything",
    fly("BOM", "GOI", *FEB, nights=4, max_stops=0)
    | stay("GOI")
    | {"people": 2, "total_max": 35000},
)
goal(
    "trip-06",
    "Delhi to Goa and back with a 4 star hotel, 2 adults, 22 to 26 January, budget 60000 for the "
    "whole trip",
    fly("DEL", "GOI", "2027-01-22", nights=4)
    | stay("GOI", stars=4)
    | {"people": 2, "total_max": 60000},
)
goal(
    "trip-07",
    "Flight and hotel: Delhi to Mumbai, 2 nights from 3 February, 1 person, trip under ₹28,000",
    fly("DEL", "BOM", "2027-02-03", nights=2) | stay("BOM") | {"total_max": 28000},
)
goal(
    "trip-08",
    "Hyderabad to Goa, 2 people, 3 nights from January 28th, hotel with pool, total under ₹50,000",
    fly("HYD", "GOI", "2027-01-28", nights=3)
    | stay("GOI", amenity="pool")
    | {"people": 2, "total_max": 50000},
)
goal(
    "trip-09",
    "We are 2, from Delhi to Goa for 4 nights in February, all in for ₹50,000, hotel with wifi",
    fly("DEL", "GOI", *FEB, nights=4) | stay("GOI", wifi=True) | {"people": 2, "total_max": 50000},
    held=True,
)
goal(
    "trip-10",
    "Goa trip from Mumbai, 3 people, 5 to 8 February, flights and hotel, total 45,000 rupees",
    fly("BOM", "GOI", "2027-02-05", nights=3) | stay("GOI") | {"people": 3, "total_max": 45000},
    held=True,
)
goal(
    "trip-11",
    "Delhi to Bengaluru, 1 person, 3 nights from 11 January, hotel and flight within ₹32,000",
    fly("DEL", "BLR", "2027-01-11", nights=3) | stay("BLR") | {"total_max": 32000},
    held=True,
)
goal(
    "trip-12",
    "Family of 4, Delhi to Goa, 3 nights in March, hotel and nonstop flights, total under 1 lakh",
    fly("DEL", "GOI", *MAR, nights=3, max_stops=0)
    | stay("GOI")
    | {"people": 4, "total_max": 100000},
    held=True,
)

# --- Flexible dates ------------------------------------------------------------------------------
goal(
    "flexible-01",
    "What is the cheapest day to fly from Delhi to Goa in January?",
    fly("DEL", "GOI", *JAN, cheap=1.05),
)
goal(
    "flexible-02",
    "Delhi to Goa and back for 3 nights, any time from 10 to 20 January, 2 people, "
    "as cheap as possible",
    fly("DEL", "GOI", "2027-01-10", "2027-01-20", nights=3, cheap=1.05) | {"people": 2},
)
goal(
    "flexible-03",
    "Mumbai to Goa and back, 2 nights in the first week of February",
    fly("BOM", "GOI", "2027-02-01", "2027-02-07", nights=2),
)
goal(
    "flexible-04",
    "Delhi to Varanasi for 2 nights, sometime between 1 and 15 February, with a hotel, "
    "under ₹20,000 in total",
    fly("DEL", "VNS", "2027-02-01", "2027-02-15", nights=2) | stay("VNS") | {"total_max": 20000},
)
goal(
    "flexible-05",
    "When is it cheapest to fly from Bombay to Goa in February?",
    fly("BOM", "GOI", *FEB, cheap=1.05),
    held=True,
)
goal(
    "flexible-06",
    "Goa from Delhi in the second half of March, 4 nights, hotel and flights below ₹55,000 for two",
    fly("DEL", "GOI", "2027-03-16", "2027-03-31", nights=4)
    | stay("GOI")
    | {"people": 2, "total_max": 55000},
    held=True,
)

# --- Impossible goals ----------------------------------------------------------------------------
goal(
    "impossible-01",
    "Delhi to Goa for 2 people, 3 nights in January, flight and hotel under ₹15,000 total",
    fly("DEL", "GOI", *JAN, nights=3) | stay("GOI") | {"people": 2, "total_max": 15000},
    no_plan="budget|total|15,000",
)
goal(
    "impossible-02",
    "Nonstop flight from Delhi to Goa on January 14th under ₹3,000",
    fly("DEL", "GOI", "2027-01-14", max_stops=0, max_fare=3000),
    no_plan="price|3,000",
)
goal(
    "impossible-03",
    "5 star hotel in Goa from January 20th for 2 nights under ₹2,000 a night",
    stay("GOI", day="2027-01-20", nights=2, stars=5, max_night=2000),
    no_plan="price|2,000|star",
)
goal(
    "impossible-04",
    "Mumbai to Goa, 4 people, 5 nights in February, flights and hotel, everything under ₹20,000",
    fly("BOM", "GOI", *FEB, nights=5) | stay("GOI") | {"people": 4, "total_max": 20000},
    no_plan="budget|total|20,000",
)
goal(
    "impossible-05",
    "4 of us from Delhi to Kochi for 3 nights from 10 February with a hotel, max ₹30,000 for the "
    "whole trip",
    fly("DEL", "COK", "2027-02-10", nights=3) | stay("COK") | {"people": 4, "total_max": 30000},
    held=True,
    no_plan="budget|total|30,000",
)

# --- "No", changes and removed filters -----------------------------------------------------------
goal(
    "change-01",
    ["Flights from Delhi to Goa on January 14th under ₹5,000", "Forget the price limit"],
    fly("DEL", "GOI", "2027-01-14") | {"no_complaint": "5,000|price"},
)
goal(
    "change-02",
    ["Delhi to Goa on January 14th", "Anything except Air India Express"],
    fly("DEL", "GOI", "2027-01-14", not_airline="Air India Express"),
)
goal(
    "change-03",
    [
        "Mumbai to Goa, 2 people, 14 to 17 January, flight and hotel, total under 35000",
        "Make it 4 nights",
    ],
    fly("BOM", "GOI", "2027-01-14", nights=4) | stay("GOI") | {"people": 2, "total_max": 35000},
)
goal(
    "change-04",
    ["Delhi to Goa on January 20th for 3 nights with a hotel", "Sorry, from Mumbai, not Delhi"],
    fly("BOM", "GOI", "2027-01-20", nights=3) | stay("GOI"),
    held=True,
)
goal(
    "change-05",
    ["A 5 star hotel in Goa from February 3rd for 2 nights", "4 stars is enough, but with a pool"],
    stay("GOI", day="2027-02-03", nights=2, stars=4, amenity="pool"),
    held=True,
)

# --- Missing information -------------------------------------------------------------------------
goal(
    "missing-01",
    "I want to fly to Goa on January 14th",
    fly("DEL", "GOI", "2027-01-14"),
    asks="origin",
    answers={"origin": "From Delhi"},
)
goal(
    "missing-02",
    "A hotel in Goa from February 2nd",
    stay("GOI", day="2027-02-02", nights=3),
    asks="nights",
    answers={"nights": "3 nights"},
)
goal(
    "missing-03",
    "Flights from Mumbai to Goa",
    fly("BOM", "GOI", "2027-01-21"),
    asks="date",
    answers={"date": "January 21st"},
)
goal(
    "missing-04",
    "Plan a trip from Delhi in January, 3 nights, 2 people, flight and hotel, total 60000",
    fly("DEL", "GOI", *JAN, nights=3) | stay("GOI") | {"people": 2, "total_max": 60000},
    held=True,
    asks="destination",
    answers={"destination": "Goa"},
)

_OTHER = json.loads((Path(__file__).parent / "other_words.json").read_text())
GOALS_IN_OTHER_WORDS: list[Goal] = [g | {"words": "other"} | _OTHER[g["id"]] for g in GOALS]

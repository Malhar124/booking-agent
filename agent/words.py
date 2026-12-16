"""What the words of a message mean: a booking, a yes, a goodbye, an option by its name, and which
of the values that the model read were really said. All of it is code, so it is the check on the
model (ADR-003)."""

from __future__ import annotations

import re
from typing import Any

from agent import sgd
from agent.dates import CLOCK, clock_times, month_days
from agent.sgd import SEARCHES

Json = dict[str, Any]

CONFIRM = "Please confirm."  # the start of an answer that shows a booking to confirm
NUMBERS = "zero one two three four five six seven eight nine ten".split()
DONTCARE_SAID = r"\bany\b|don'?t care|doesn'?t matter|no preference|anything|whatever|either"
# shortcut: topic words cover the yes/no and price slots of Restaurants_1, Hotels_1 and
# Flights_1 only; a yes/no slot with no entry never passes. Upgrade: an entry per new service.
TOPIC = {
    "serves_alcohol": "alcohol|drink|bar|wine|beer",
    "has_live_music": "music|live",
    "has_wifi": "wifi|wi-fi|internet",
    "refundable": "refund",
    "price_range": "price|cheap|expensive|pricey|afford|budget|moderate|inexpensive|cost",
}


SEARCH_OF = {booking: s for s, (booking, _) in SEARCHES.items()}
# shortcut: English words picked for SGD's three services (94.2% of its turns, ADR-003).
# Upgrade: more words, or a classifier, when a service or language is added.
BOOK_SAID = r"\b(book|booking|reserve|reservation|buy|purchase|secure)\b"
BOOK_OFFERED = rf"[^.!?\n]*{BOOK_SAID}[^.!?\n]*\?"  # a question that offers a booking
YES_SAID = r"\b(yes|yeah|yep|sure|ok|okay|please|go ahead|do it|that works|sounds good)\b"
SEARCH_SAID = r"\b(find|search|look for|looking for|show me|other|another|different)\b"
CLOSE_SAID = r"\b(thanks|thank you|bye|goodbye|that'?s (all|it)|that (is|was|will be) (all|it))\b"
CLOSE_WORDS = set(  # a message with another word can hold a request or a value
    "thanks thank you so very much a lot again bye goodbye good great nice day night one have "
    "no nope not now ok okay alright that that's thats is was will be all it for the your help "
    "i i'm im am done nothing else and just today needed need appreciate assistance helping "
    "everything perfect".split()
)
ROUND_TRIP_SAID, ONE_WAY_SAID = r"round ?-?trip|\breturn", r"one ?-?way"


def next_intent(service: Json, current: str | None, context: str, message: str) -> str:
    """The intent after a user message, from its words: the local model was right less often
    than keeping the current intent (ADR-003).

    A booking word, or yes to an agent question that offers a booking, books the current search.
    A search word or another flight kind searches. Anything else keeps the current intent.
    """
    said = message.lower()
    names = {i["name"] for i in service["intents"]}
    first = next(i["name"] for i in service["intents"] if not i["is_transactional"])
    find = SEARCH_OF.get(current or "", current) or first
    if re.search(ROUND_TRIP_SAID, said) and "SearchRoundtripFlights" in names:
        find = "SearchRoundtripFlights"
    elif re.search(ONE_WAY_SAID, said) and "SearchOnewayFlight" in names:
        find = "SearchOnewayFlight"
    offered = re.search(BOOK_OFFERED, context.lower()) and re.search(YES_SAID, said)
    if re.search(BOOK_SAID, said) or offered:
        return SEARCHES[find][0]
    if (
        current
        and current in SEARCH_OF
        and find == SEARCH_OF[current]
        and not re.search(SEARCH_SAID, said)
    ):
        return current  # a booking stays until the user asks for a search
    return find


def _number_said(value: str, said: str) -> bool:
    return re.search(rf"\b({value}|{NUMBERS[int(value)]})\b", said) is not None


def _listed_value_said(slot: str, value: str, said: str) -> bool:
    if value.isdigit() and int(value) < len(NUMBERS):
        return _number_said(value, said)
    if value in ("True", "False") or slot in TOPIC:
        return slot in TOPIC and re.search(TOPIC[slot], said) is not None
    return value.lower() in said


def ground(service: Json, values: Json, said: str) -> tuple[Json, Json]:
    """SGD's span rule, made stricter for listed values. Returns kept, dropped.

    A free-text value must appear in what the user or the agent just said; a number may appear
    as its word ("two" for 2) and a time in another form ("19:00" for "7 pm"). A date in another
    form becomes the words that were said: for "January 12th" the local model wrote "2022-01-12",
    with a year of its own. A listed (enum) value passes the grammar whatever was said, so it
    needs a sign: the value, its number word, or a topic word ("wifi" for has_wifi). "dontcare"
    needs a phrase such as "any" or "doesn't matter".
    """
    said_days = month_days(said)
    listed = {s["name"] for s in service["slots"] if s["is_categorical"]}
    said = said.lower()
    kept: Json = {}
    dropped: Json = {}
    for k, v in values.items():
        if not isinstance(v, str):
            ok = True
        elif v.lower() == sgd.DONTCARE:
            ok = re.search(DONTCARE_SAID, said) is not None
        elif k in listed:
            ok = _listed_value_said(k, v, said)
        else:
            v = v.strip()
            if "date" in k and v.lower() not in said:
                v = next((said_days[d] for d in month_days(v) if d in said_days), v)
            number = v.isdigit() and int(v) < len(NUMBERS) and _number_said(v, said)
            clock = "time" in k and CLOCK.fullmatch(v.lower())  # "19:00" for "7 pm"
            same_time = bool(clock and clock_times(v) & clock_times(said))
            ok = v.lower() in said or number or same_time
        (kept if ok else dropped)[k] = v
    return kept, dropped


def closes(context: str, message: str) -> bool:
    """Whether a message only says thanks or goodbye.

    Both models fail on such a message: the local model read a city in "that is all", and the
    planner repeated the last search or invented results.
    """
    said = message.lower().replace("\u2019", "'")
    if "?" in said or not set(re.findall(r"[^\s.,!;:-]+", said)) <= CLOSE_WORDS:
        return False
    if context.startswith(CONFIRM) and not re.search(
        r"\b(no|nope|not|nothing|bye|goodbye)\b", said
    ):
        return False  # "great, thank you" accepts the booking: show it again
    if "?" in context and "anything else" not in context and re.search(YES_SAID, said):
        return False  # "ok thanks" accepts the agent's offer
    return re.search(CLOSE_SAID, said) is not None


PLACES = {"first": 0, "second": 1, "third": 2, "last": -1}
# "the first one", but not "the first of March"
PLACE = rf"\bthe ({'|'.join(PLACES)}) (?:one|option|flight|hotel|restaurant)\b"


def named_option(
    results: list[dict[str, str]], searched: str | None, message: str
) -> dict[str, str] | None:
    """The shown option that the message names, by its name (its first shown field) or by its
    place in the list, else None.

    The longest name wins, so "Il Forno Bistro" beats "Il Forno". Two options with the same
    name (two Delta flights) name neither: the agent asks instead of guessing.
    """
    if not searched or not results:
        return None
    key, said = SEARCHES[searched][1][0], message.lower()
    # A whole word: SGD has a restaurant named "B", and "Toro" is inside "Toronto".
    hits = [
        r
        for r in results
        if r.get(key) and re.search(rf"(?<!\w){re.escape(r[key].lower())}(?!\w)", said)
    ]
    if not hits and (place := re.search(PLACE, said)):
        n = PLACES[place[1]]
        return results[n] if n < len(results) else None
    longest = max((len(r[key]) for r in hits), default=0)
    best = [r for r in hits if len(r[key]) == longest]
    return best[0] if len(best) == 1 else None

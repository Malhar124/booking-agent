"""What the words of a message mean: a booking, a yes, a goodbye, an option by its name, and which
of the values that the model read were really said. All of it is code, so it is the check on the
model (ADR-003)."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import chain
from typing import Any

from agent import sgd
from agent.dates import CLOCK, clock_times, india_today, month_days, to_date
from agent.money import AMOUNT, Currency, digits, is_in, number, words
from agent.sgd import SEARCHES

Json = dict[str, Any]

CONFIRM = "Please confirm."  # in each answer while a booking waits
NUMBERS = "zero one two three four five six seven eight nine ten".split()
DONTCARE_SAID = (
    r"\bany\b|don'?t (?:really )?care|doesn'?t matter|no preference|anything|whatever|either"
    r"|don'?t have (?:a|any) [^.,\n]*preference"
)
# "any" in a question: "is there anything under 4k?". The local model read it as no preference for
# each field, also the cities. On SGD this closes 1,143 of 1,408 wrong turns and 1 of 56 right ones.
ASKS_ANY = (
    r"\b(?:is|are|was|were) there any(?:thing)?\b"
    r"|\b(?:have|has|find|see|get|got|show|know)(?: me| of)? any(?:thing)?\b"
    r"|\banything(?= (?:under|below|cheaper|less|else|more|better|with|that|in|on|near|around|for"
    r"|to|from|at|within|up)\b)"
)
# No SGD user leaves the city, the travel day or the nights open: a search cannot run without them.
NEVER_OPEN = re.compile(r"city|destination|_date$|number_of_days")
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


# A no before a booking word of the same clause, or a question about a booking, is no order.
NO_BOOKING = rf"(?:\bnot\b|n't|\bnever\b|\bno need\b)[^.,;!?]*{BOOK_SAID}"
ASKS_TO_BOOK = (
    r"\b(?:can|could|would|will|may|shall) (?:you|we|i)\b|\bplease\b|\blet'?s\b|possible to"
)
ABOUT_BOOKING = r"\b(?:cancel|refund|refundable|change)\b"


def _lower(message: str) -> str:
    return message.lower().replace("\u2019", "'")


def orders(message: str) -> bool:
    """Whether the message asks to book: "book it", but not "don't book it" or "is the booking
    refundable?"."""
    for sentence in re.split(r"(?<=[.!?;\n])", _lower(message)):
        question = sentence.strip().endswith("?")
        if question and (
            not re.search(ASKS_TO_BOOK, sentence) or re.search(ABOUT_BOOKING, sentence)
        ):
            continue
        if re.search(BOOK_SAID, sentence) and not re.search(NO_BOOKING, sentence):
            return True
    return False


YES = (
    r"\b(?:yes|yeah|yep|yup|sure|ok|okay|go ahead|confirm|confirmed|correct|that works"
    r"|sounds good)\b"
)
NO = r"\b(?:no|nope|not|don't|cancel|stop|never ?mind)\b"
DO_IT = r"\b(?:do|book|reserve|buy|take) (?:it|that|this|the table)\b"
ANSWER_WORDS = set(
    "yes yeah yep yup sure ok okay go ahead confirm confirmed correct that works sounds good no "
    "nope not don't do cancel stop never mind nevermind book reserve buy take it this the table "
    "booking reservation please thanks thank you that's right now for me just great perfect fine "
    "all is then i'll we'll absolutely definitely".split()
)


def yes_or_no(message: str) -> bool | None:
    """The answer to "Please confirm": only when each word is a word of such an answer. "Yes, but
    at 8 pm" is a change, so it is neither: the booking must show again before it is booked."""
    said = _lower(message)
    if not set(re.findall(r"[^\s.,!;:-]+", said)) <= ANSWER_WORDS:
        return None
    yes, no, do_it = (re.search(p, said) for p in (YES, NO, DO_IT))
    if no:
        return (
            None if yes or (do_it and not re.search(r"\b(?:don't|not|cancel)\b", said)) else False
        )
    return True if yes or do_it else None


def next_intent(service: Json, current: str | None, context: str, message: str) -> str:
    """The intent after a user message, from its words: the local model was right less often
    than keeping the current intent (ADR-003).

    A booking word, or yes to an agent question that offers a booking, books the current search.
    A search word or another flight kind searches. Anything else keeps the current intent.
    """
    said = _lower(message)
    names = {i["name"] for i in service["intents"]}
    first = next(i["name"] for i in service["intents"] if not i["is_transactional"])
    find = SEARCH_OF.get(current or "", current) or first
    if re.search(ROUND_TRIP_SAID, said) and "SearchRoundtripFlights" in names:
        find = "SearchRoundtripFlights"
    elif re.search(ONE_WAY_SAID, said) and "SearchOnewayFlight" in names:
        find = "SearchOnewayFlight"
    offered = re.search(BOOK_OFFERED, context.lower()) and re.search(YES_SAID, said)
    if orders(message) or offered:
        return SEARCHES[find][0]
    if (
        current
        and not re.search(NO_BOOKING, said)
        and current in SEARCH_OF
        and find == SEARCH_OF[current]
        and not re.search(SEARCH_SAID, said)
    ):
        return current  # a booking stays until the user asks for a search
    return find


# Over 12,485 SGD turns a word for exactly one topic was wrong in 3 of 4,205 (ADR-013).
TOPIC_WORDS: dict[sgd.Domain, str] = {
    "restaurant": "restaurants?|eat|eating|dinner|lunch|brunch|food|cuisine|dine|dining|table",
    "hotel": "hotels?|motels?|inns?|accommodations?|lodging|(?:place|somewhere) to stay"
    "|where (?:can|could|should) (?:i|we) stay",
    "flight": "flights?|fly|flying|plane|airplanes?|airfare|round[- ]?trips?",
}


def topic_said(message: str) -> sgd.Domain | None:
    """The topic that the message names, or None when it names none or more than one."""
    said = _lower(message)
    topics = [t for t, words in TOPIC_WORDS.items() if re.search(rf"\b(?:{words})\b", said)]
    return topics[0] if len(topics) == 1 else None


# "a cheaper one", "which one": no number, unless it counts something ("that one room").
ONE_OF_THEM = (
    r"\b(?:the|that|this|which|another|any|other|first|second|third|last|different|\w+er) one\b"
    r"(?! (?:room|person|passenger|adult|guest|traveller|ticket|seat|night|day|star|stop)\b)"
)


def _number_said(value: str, said: str) -> bool:
    if value == "1":
        said = re.sub(ONE_OF_THEM, " ", said)
    return re.search(rf"\b({value}|{NUMBERS[int(value)]})\b", said) is not None


def _listed_value_said(slot: str, value: str, said: str) -> bool:
    if value.isdigit() and int(value) < len(NUMBERS):
        return _number_said(value, said)
    if value in ("True", "False") or slot in TOPIC:
        return slot in TOPIC and re.search(TOPIC[slot], said) is not None
    return value.lower() in said


# Words for the wishes that a user can take back. Only optional slots: a search needs the others.
WISH_WORDS = TOPIC | {
    "airlines": "airline|carrier",
    "seating_class": "class|cabin|seat",
    "star_rating": r"stars?\b",
    "number_stops": r"stops?\b|non-?stop|direct|layover",
    "max_price": "price|budget|limit|cost",
}
CLAUSES = r"[.,;!?\n]|(?<!anything )\bbut\b(?! not)|\band (?=(?:it|i|we|the)\b)"
NO_NEED = (
    r"\b(?:forget|remove|drop|ignore|skip|never ?mind|no longer|no need|(?:is|are) not important)\b"
    r"|(?:n't|\bnot?) (?:\w+ )?(?:need|matter|care|mind|have to)\b"
)
# "any airline is fine", but not "are there any airlines with wifi?"
FITS = r"(?: (?:is|are|works?|will|would|goes)\b|\s*$)"
# The words before a day that is not the first one: "until", "10-13 March", "check out on", "not on"
NOT_THE_START = re.compile(
    r"(?:\b(?:to|until|till|through|by|and|out|leav\w*|not)\s+(?:(?:on|from)\s+)?(?:the\s+)?"
    r"|[-\u2013]\s*)$",
    re.I,
)
ANY_OF = ("airlines", "seating_class", "star_rating", "price_range", "max_price")
EXCEPT = (
    r"\b(?:except(?: for)?|other than|apart from|avoid|anything but|without|never|not?)\b"
    r"|n't (?:want|like|fly|use|take|have|serve|sell|play)\b"
)
# "No I want Delta": after one of these words, the "no" is an answer to something else.
NEW_THOUGHT = r"\b(?:i|we|you|it|that|this|is|please|find|show|look|search|suggest|give|book)\b"
AVOIDABLE = ("airlines", "cuisine", "restaurant_name", "hotel_name")  # an option has these fields


@dataclass
class Denied:
    """What a message says no to."""

    cleared: set[str] = field(default_factory=set)  # wishes that go: "I don't need wifi"
    false: set[str] = field(default_factory=set)  # "without alcohol"
    avoid: dict[str, list[str]] = field(default_factory=dict)  # "anything except Delta"
    dropped: set[str] = field(default_factory=set)  # slots with a value that the user denies
    wish: str = ""  # what stays of the free wishes


def _name(value: str) -> str:
    return re.sub(r" (airlines|airways)$", "", value.lower())


def says(value: str, text: str) -> bool:
    """Whether a lower-case text has this name as whole words."""
    return re.search(rf"(?<!\w){re.escape(_name(value))}(?!\w)", text) is not None


def one_day(message: str) -> str | None:
    """The only day in a message, in the user's words. None for the end of a stay."""
    days = list(month_days(message).values())
    if len(days) != 1 or NOT_THE_START.search(message[: message.find(days[0])]):
        return None
    return days[0]


def denied(service: Json, values: Json, message: str, known: Json | None = None) -> Denied:
    """`values` is what the model read from the message, `known` what the user wished before."""
    out, known = Denied(), known or {}
    out.wish = known.get("wish", "")
    slots = {s["name"]: s for s in service["slots"]}
    wishes = {k: w for k, w in WISH_WORDS.items() if k in slots}
    for clause in re.split(CLAUSES, _lower(message)):
        out.cleared |= {
            k
            for k in ANY_OF
            if k in wishes and re.search(rf"\bany (?:other )?(?:{wishes[k]})s?{FITS}", clause)
        }
        if re.search(NO_NEED, clause):
            out.cleared |= {k for k, words in wishes.items() if re.search(words, clause)}
            out.cleared |= {k for k in wishes if k in known and says(known[k], clause)}
            said = wish_words(clause)
            out.wish = "; ".join(w for w in split_wish(out.wish) if not wish_words(w) & said)
            continue
        if not (no := re.search(EXCEPT, clause)):
            continue
        after = re.split(NEW_THOUGHT, " ".join(clause[no.end() :].split()[:5]))[0]
        for k, slot in slots.items():
            if slot["is_categorical"] and "True" in slot["possible_values"]:
                if k in TOPIC and re.search(TOPIC[k], after):
                    out.false.add(k)
                continue
            listed = slot["possible_values"] if k in AVOIDABLE else []
            for v in dict.fromkeys([*listed, values.get(k)]):
                if not isinstance(v, str) or v.isdigit() or "date" in k or "time" in k:
                    continue  # "I'm not back until the 11th" gives a date
                if says(v, after):
                    out.dropped.add(k)
                    if k in AVOIDABLE:
                        out.avoid.setdefault(k, []).append(v)
    return out


# Words that say nothing about a wish: "a hotel that is near the beach" is about a beach.
PLAIN = set(
    "a adult adults also an and any are at be best but by can close day days do family fewer find "
    "fine flight flights for free friend friends from get give good great guest guests has have "
    "hotel hotels husband i in is it less like low lower me more must my near nearby need needs "
    "nice night nights of ok okay on or our passenger passengers people person place please really "
    "restaurant restaurants room rooms should so some somewhere that the there this ticket tickets "
    "to too total very want we wife with would".split()
)


# Words that lose nothing when no rule reads them, in English and in Hindi. "Different" or
# "couple" is not here: the user must know that the plan does not use such a word.
SMALL_TALK = (
    PLAIN
    | CLOSE_WORDS
    | set(
        "about above accommodation actually after ahead air airfare airline airlines airport "
        "all already always amount another anyone anything around arrival arrive arriving as "
        "ask available avoid away back because been before being between book booked booking "
        "bookings both budget buy came cancel category cheap cheaper check class combined come "
        "comes coming complete cost costs could date dates deal deals dear depart departing "
        "departure did didn do does doesn doing don dont down during each either else enough "
        "ever every everyone except fare fares few first fly flying following forget go goes "
        "going gonna got had hasn having he hello help her here hey hi him his hmm holiday "
        "holidays home hope how idea if include included includes including inclusive inr "
        "instead into isn its just keep kindly know lakh lakhs last leave leaves leaving let "
        "lets limit list live ll look looking love made make makes making many max maximum may "
        "maybe me might min mine minimum miss money month months most much myself never next "
        "note number off only onwards open option options order other others ours out over "
        "overall own package pax pay per pick place places plan planning plans plus possible "
        "possibly prefer preferably preferred price prices pricing put quick quickly rate "
        "rating re reach ready recommend remove required requirement reservation reserve return "
        "returning round rs rupee rupees same say search see send set she show since single "
        "skip solo something sometime sorry spend start starting stay staying stays still such "
        "suggest sure take tell than their them then these they thing things think this those "
        "till time times too total travel traveler travelers traveling traveller travellers "
        "travelling trip trips try two under until up us use using vacation ve via visit "
        "visiting wait wanna want wanted wants way week weekend weeks well were what when where "
        "which while who whole why will wish within without won works year years yes yet you "
        "below cap capped upto "
        "aap aur bas bataiye batana batao beech bhai bhi chahie chahiye chaiye chalega chalo "
        "chhod chor de dedo dekho dena dijiye dikha dikhao din do ek hai hain hata hatao ho "
        "hoga hona hum hume humein jaana jana jane jao ji ka kar karke karna karo kaun kaunse "
        "ke ki kitna kitne ko koi kuch kya lena liye log main me mein mera mere meri mujhe nahi "
        "nahin padega padegi par pe raat saath se tak to toh wala wale wali ya yaar ".split()
    )
)
# What a phrase does not need at its ends: "and for our honeymoon in" (January)
_JOINS = r"(?:an?|and|at|but|by|from|in|is|of|on|or|so|the|to|with)"


def left_over(phrase: str) -> str:
    """The part of a phrase that says something, or nothing when it is only small talk."""
    words_of = re.findall(
        r"(?<!\w)(?:[^\W\d_]{2,}|(?=[^\W\d_]*\d)\w+)", re.sub(r"['\u2019]\w+", "", phrase.lower())
    )
    if set(words_of) <= SMALL_TALK:
        return ""
    return re.sub(rf"^(?:{_JOINS}\s+)+|(?:\s+{_JOINS})+$", "", phrase.strip(), flags=re.I)


def wish_words(wish: str) -> set[str]:
    return set(re.findall(r"[a-z]+", wish.lower())) - PLAIN


def split_wish(wish: str) -> list[str]:
    return [w for w in wish.split("; ") if w]


# What no field holds: "quiet", "with a terrace", "arriving before noon". A phrase stops before the
# next detail ("in San Diego"). The local models lost these words, or put a city in their place.
# shortcut: the words below only. The trip keeps other words in quotes, and nothing checks them.
STYLE = (
    "quiet|silent|cosy|cozy|romantic|modern|charming|luxury|luxurious|historic|trendy|fancy|stylish"
    "|family[- ]run|central|downtown|beachfront|beachside|seaside|accessible|vegan|vegetarian"
    "|halal|kosher|gluten[- ]free|organic"
)
WISH_SAID = re.compile(
    r"\b(?:not )?(?:(?:with(?! (?:the |a )?(?:book|buy|purchas|find|mak|arrang|reserv|return)\w*)"
    r"|near(?! future)|close to|next to|beside|overlooking|walking distance"
    r"|that (?:has|have|allows?|accepts?|offers?)|where (?:we|i|you) can"
    r"|(?:arriv|land|leav|depart)(?:e|es|s|ing) (?:before|after|by|around|early|late|in the))\b"
    r"(?: [^\s,.;!?]+)*?"
    r"(?= (?:in|from|on|for|to|and|but|or|so|with|please|at|of|under|below)\b|[,.;!?\n]|$)"
    rf"|(?:\w+[- ])?friendly\b|(?:{STYLE})\b"
    r"|(?:beach|pool|spa|gym)(?= (?:hotels?|resorts?|stay)\b))",
    re.I,
)
# BookingDesk also takes a thing with no "with" before it ("I need parking", "no smoking rooms").
# The other agent does not: there, "does it have parking?" is a question about a result.
THING = (
    r"(?:an? )?(?:free |private |swimming |infinity |rooftop |heated |airport )?(?:pool|gym|spa"
    r"|breakfast|parking|balcony|sauna|jacuzzi|bath ?tub|kitchen(?:ette)?|elevator|room service"
    r"|cancellation|(?:sea|ocean|mountain|lake|river|valley)[- ](?:view|facing)|cab|taxi|transfer"
    r"|pick-?up|shuttle|rental car|car rental|travel insurance|(?:\d+ ?kg )?(?:check(?:ed|-in) )?"
    r"(?:bags?|baggage|luggage)|(?:window|aisle) seats?|extra bed)"
    r"|air[- ]condition(?:ing|er|ed)|(?:non-?)?(?:smoking|refundable)"
    r"|(?:away|far) from(?: [^\s,.;!?]+){1,4}"
)
WISH_TOO = re.compile(rf"{WISH_SAID.pattern}|(?<![\w-])(?:{THING})(?![\w-])", re.I)


# "I do not want a noisy hotel that is near the highway": what can stand between the "not" and the
# wish. With any other word, the "not" is about that word: "not pay over 5000 for a hotel near".
# "*+" never gives a word back: with "*", a message of 30 times "hotel" took minutes.
_STAY = r"(?:hotels?|resorts?|hostels?|rooms?|places?|areas?|propert(?:y|ies)|accommodation)\b"
_BETWEEN = (
    r"(?: (?:to|stay(?:ing)?|sleep|be|being|book|get|have|put|us|me|it|anything|something|somewhere"
    r"|anywhere|in|at|on|a|an|any|the|my|our|one|that|which|is|are|located|right|too|so|very"
    rf"|{_STAY}|(?!stops?\b|layovers?\b|connections?\b|flights?\b)[\w-]+(?= {_STAY}))\b)*+"
)
UNWANTED = re.compile(
    r"(?:(?:n't|\bdont|\bnot|\bnever) (?:really )?"
    r"(?:want|like|prefer|wish|stay|book|put|choose|pick|be|give|show)"
    r"|(?<!why )(?<!there )(?<!there is )\b(?:avoid(?:ing)?|nothing|nowhere|no|not|never))"
    rf"{_BETWEEN} $"
)


def _said(clause: str, wishes: re.Pattern[str] = WISH_SAID) -> Iterator[tuple[str, str]]:
    """Each wish of a clause, and how to keep it: "not near the highway" when the user does not want
    it."""
    end, unwanted = 0, False
    for m in wishes.finditer(clause):
        also = unwanted and re.fullmatch(rf" n?or{_BETWEEN} ", _lower(clause[end : m.start()]))
        unwanted = bool(also or UNWANTED.search(_lower(clause[: m.start()])))
        end = m.end()
        yield m[0], f"not {m[0]}" if unwanted else m[0]
        unwanted = unwanted or m[0].lower().startswith("not ")


def _wishes(
    names: set[str], values: Json, message: str, wishes: re.Pattern[str] = WISH_SAID
) -> list[str]:
    """The wishes of a message that none of `values` holds, in the user's words. `names`: the
    fields of this topic, which take their own words ("wifi")."""
    held = " ".join(map(str, values.values())).lower()
    fields = "|".join(words for k, words in WISH_WORDS.items() if k in names) or "(?!)"
    return [
        kept
        for clause in re.split(CLAUSES, message)
        if not re.search(NO_NEED, _lower(clause))
        for wish, kept in _said(clause, wishes)
        if any(
            not re.search(rf"\b{w}\b", held) and not re.match(fields, w) for w in wish_words(wish)
        )
    ]


def free_wishes(message: str) -> list[str]:
    """The wishes about a flight or a hotel that only the words of the user hold."""
    names = {"star_rating", "has_wifi", "number_stops", "max_price"}
    return _wishes(names, {}, message, WISH_TOO)


KIND_OF_FOOD = r"(?<!\bfast)(?<!\bsoul)(?<!\bstreet) (?:food|cuisine|restaurants?|places?)$"


def own_fields(service: Json, values: Json, message: str, currency: Currency = "USD") -> Json:
    """`values` with the limits that code reads, and a wish only for what no other field holds."""
    names, values = {s["name"] for s in service["slots"]}, dict(values)
    budget, limit = trip_budget(message, currency), price_limit(message, currency)
    other = None if budget or limit else next(chain(_totals(message), _limits(message)), None)
    limit = None if budget else limit
    limits = {"max_price": limit, "number_stops": stops_said(message)}
    values |= {k: str(v) for k, v in limits.items() if k in names and v is not None}
    if isinstance(food := values.get("cuisine"), str):
        values["cuisine"] = re.sub(KIND_OF_FOOD, "", food, flags=re.I)  # "Italian food"
    wishes = _wishes(names, values, message) if "wish" in names else []
    if other and "wish" in names:  # the search cannot compare it, so the answer must say so
        wishes.append(f"at most {words(other)}")
    if wishes:
        values["wish"] = "; ".join(dict.fromkeys(wishes))
    return values


NONSTOP = (
    r"\bnon[- ]?stop\b|\bdirect(?: (?:flights?|route|connection|one|only)\b|$)"
    r"|\b(?:only|fly|be) direct\b"
    r"|(?:\bno|\bwithout|n't (?:want|like|have))(?: any| a)?"
    r" (?:stops?|stopovers?|layovers?|connections?)\b"
)
ONE_STOP = (
    r"(?:at most|max(?:imum)?|up ?to|no more than) (?:one|1|a single) (?:stop|layover|connection)"
    r"|\b(?:one|1) (?:stop|layover|connection) (?:max|or less|at most)"
)


def stops_said(message: str) -> str | None:
    """The highest number of stops that the user takes: "0" or "1"."""
    for clause in re.split(CLAUSES, _lower(message)):
        clause = clause.strip()
        if not re.search(NO_NEED, clause):
            if re.search(NONSTOP, clause):
                return "0"
            if re.search(ONE_STOP, clause):
                return "1"
    return None


LIMITS = (
    r"(?P<cue>\b(?:under|below|less than|(?:not|no) (?:more than|above|over)|cheaper than"
    r"|at most|up ?to|within|max(?:imum)?(?: of| is)?|budget(?: is| of)?|cap(?:ped)?(?: at| of)?)"
    r"|<=?|(?:n't|\bnot|\bcannot)(?: \w+){1,3} (?:more than|over|above))"
    rf"(?: about| around)?\s*{AMOUNT}",
    rf"(?P<cue>){AMOUNT}\s*(?:(?:a|per) night\s*)?"
    r"(?:or less|or under|max(?:imum)?\b|at most|tops|is (?:the|my|our) (?:max|limit))",
)
# After a price with no currency sign: "under 5000 a night", but not "under 500 metres".
PRICE_ENDS = re.compile(
    r"\s*(?:$|[.,;!?\n]|(?:a|per|each|in|on|for|from|to|at|and|but|with|near|total|please)\b)"
)
TOTAL = (
    r"\b(?:(?:whole|entire|total) (?:trip|budget|journey|holiday|vacation)|in total|altogether"
    r"|all together|for everything|for (?:the|this|my|our) trip)\b"
    rf"|{AMOUNT}\s*total\b"
)


def _limits(message: str) -> Iterator[re.Match[str]]:
    """Each highest price that the message names, in any currency."""
    said = digits(_lower(message))
    for pattern in LIMITS:
        for m in re.finditer(pattern, said):
            price = number(m) >= 100 and PRICE_ENDS.match(said, m.end())
            if m["before"] or m["after"] or "budget" in m["cue"] or price:
                yield m


def _totals(message: str) -> Iterator[re.Match[str]]:
    """Each amount for the whole trip, not for one flight or one night, in any currency."""
    for clause in re.split(r"[.;!?\n]|, (?!\d)", digits(_lower(message))):
        if re.search(TOTAL, clause):
            for m in re.finditer(AMOUNT, clause):
                if m["before"] or m["after"] or "budget" in clause or number(m) >= 100:
                    yield m


def _first(found: Iterator[re.Match[str]], currency: Currency) -> int | None:
    """The first amount with the sign of this currency, or with no sign."""
    ours = (m for m in found if not (m["before"] or m["after"]) or is_in(m, currency))
    return next(map(number, ours), None)


def trip_budget(message: str, currency: Currency = "USD") -> int | None:
    """What the user has for the whole trip. Another currency is not read."""
    return _first(_totals(message), currency)


def price_limit(message: str, currency: Currency = "USD") -> int | None:
    """The highest price that the user names. Another currency is not read."""
    return _first(_limits(message), currency)


FOR_FLIGHT = r"\b(?:flights?|fly|flying|(?:air ?)?fares?|tickets?)\b"
FOR_HOTEL = r"\b(?:hotels?|resorts?|hostels?|accommodation|stay|rooms?)\b"


A_NIGHT = r"\s*(?:a|per|each|/)\s*night\b"
LOWEST = r"\b(?:above|over|more than|at least|min(?:imum)?(?: of)?) ?$"
_ONE = r"(?:person|head|adult|travell?er|passenger|pax|guest|ticket|seat)\b"
FOR_EACH = (
    rf"\s*(?:for )?(?:(?:per|an?|each|every|/)\s*{_ONE}|pp\b|each of us\b"
    r"|each\b(?! (?:way|night|room|day|direction|leg|trip|flight|hotel)))"
)


def price_limits(message: str, currency: Currency) -> list[tuple[int, str, str, bool]]:
    """Each amount that the user names in this currency, its words, what it is for, and whether it
    is for each person. What it is for: "night", "flight", "hotel" or "hotel total". "": the whole
    trip, or the user does not say it.
    A number with no mark counts only next to a word such as "under", "total" or "per night". A
    lowest price ("above ₹5000") is no limit that this app has."""
    sure = {number(m) for m in chain(_totals(message), _limits(message))}
    said, found = digits(_lower(message)), []
    for m in re.finditer(AMOUNT, said):
        marked = m["before"] or m["after"]
        if marked and not is_in(m, currency):
            continue
        named = re.search(
            rf"\b(?:total|budget)(?: per {_ONE})?(?: (?:of|is))? ?$", said[: m.start()]
        )
        named = named or re.match(rf"{A_NIGHT}|{FOR_EACH}", said[m.end() :])
        if number(m) not in sure and re.search(LOWEST, said[: m.start()]):
            continue
        if marked or number(m) in sure or (named and number(m) >= 100):
            found.append(m)
    out, start = [], 0  # the words of an amount begin after the amount before it
    for m in found:
        after, part = said[m.end() :], ""
        text = re.split(r"[.,:;!?\n]", said[start : m.start()])[-1]
        start = m.end()
        if each := re.match(rf"({A_NIGHT})?{FOR_EACH}", after):
            start += each.end()
            after = (each[1] or "") + after[each.end() :]
        for_one = bool(each or re.search(rf"\bper {_ONE}", text))
        if near := re.match(
            rf"\s*(?:for|on) (?:the |a |my |our )?(?:{FOR_FLIGHT}|{FOR_HOTEL})", after
        ):
            text = near[0]  # "9000 for the flight"
            start += near.end()
        elif m is found[-1] and re.match(rf"\s*(?:with|including) (?:the |a )?{FOR_HOTEL}", after):
            text += " hotel"  # "a flight under 40000 with hotel"
        flight, hotel = re.search(FOR_FLIGHT, text), re.search(FOR_HOTEL, text)
        if re.match(A_NIGHT, after):
            part = "night"
        elif flight and not hotel:
            part = "flight"
        elif hotel and not flight:
            total = re.search(r"\btotal\b", text) or re.match(r"\s*(?:in )?total\b", after)
            part = "hotel total" if total else "hotel"
        out.append((number(m), m[0].strip(), part, for_one))
    return out


def asks_cheaper(message: str) -> bool:
    """Whether the user wants a lower price than the ones shown, and names no price."""
    said = _lower(message)
    lower = r"\bcheaper\b|\bless expensive\b|\blower (?:price|rate|fare)|\blower[- ]priced\b"
    return re.search(lower, said) is not None and not re.search(r"\d", said)


def _span(value: str, said: str) -> str | None:
    """The words of the user that are this value, with any spaces and punctuation between them:
    the model writes "Viman Nagar,Pune" for "Viman Nagar, Pune"."""
    words = r"\W+".join(re.findall(r"\w+", value))
    m = re.search(rf"(?<!\w){words}(?!\w)", said, re.I) if words else None
    return m and m[0]


def ground(service: Json, values: Json, said: str) -> tuple[Json, Json]:
    """SGD's span rule, made stricter for listed values. Returns kept, dropped.

    A free-text value must appear in what the user or the agent just said; a number may appear
    as its word ("two" for 2) and a time in another form ("19:00" for "7 pm"). A date in another
    form becomes the words that were said: for "January 12th" the local model wrote "2022-01-12",
    with a year of its own. Words that are no date do not pass as one. A listed (enum) value
    passes the grammar whatever was said, so it needs a sign: the value, its number word, or a
    topic word ("wifi" for has_wifi). "dontcare" needs a phrase such as "any" or "doesn't matter",
    and a city or a day that a search needs is never "dontcare".
    """
    said_days, as_said = month_days(said), said
    listed = {s["name"] for s in service["slots"] if s["is_categorical"]}
    said = said.lower()
    no_ask = re.sub(ASKS_ANY, " ", said)
    kept: Json = {}
    dropped: Json = {}
    for k, v in values.items():
        if not isinstance(v, str):
            ok = True
        elif v.lower() == sgd.DONTCARE:
            ok = not NEVER_OPEN.search(k) and bool(re.search(DONTCARE_SAID, no_ask))
        elif k in listed:
            ok = _listed_value_said(k, v, said)
        else:
            v = v.strip()
            if "date" in k and not _span(v, as_said):
                v = next((said_days[d] for d in month_days(v) if d in said_days), v)
            if "date" in k and not to_date(v, india_today()):
                dropped[k] = v
                continue
            number = v.isdigit() and int(v) < len(NUMBERS) and _number_said(v, said)
            clock = "time" in k and CLOCK.fullmatch(v.lower())  # "19:00" for "7 pm"
            same_time = bool(clock and clock_times(v) & clock_times(said))
            span = _span(v, as_said)
            if span and v.lower() not in said:
                v = span
            ok = bool(span) or number or same_time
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
    if CONFIRM in context and not re.search(r"\b(no|nope|not|nothing|bye|goodbye)\b", said):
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

"""The short ways in which people type a trip, written out for the rules that read it (ADR-034):
"DEL > GOI 18/21 jan 2pax" becomes "Delhi to Goa 18 to 21 jan 2 people". What has more than one
meaning stays as it is: the plan names it as not checked, or the app asks.

shortcut: cities of India, and a table of the usual wrong spellings. Upgrade: more rows.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from datetime import date
from difflib import get_close_matches

from agent.cities import ABROAD, KNOWN, NAMES, SPELLED, cities_in, left_out, plain, said_cities
from agent.dates import A_DAY, MONTH, MONTHS, OF_DAY, WEEKDAYS
from agent.words import SMALL_TALK

# --- The names of the cities
CODES = {code.lower(): names.split(", ")[0] for code, names in NAMES.items() if code not in ABROAD}
CODES |= {"del": "Delhi", "ncr": "Delhi", "mum": "Mumbai", "cal": "Kolkata"}
CODES |= {"blore": "Bengaluru", "bglr": "Bengaluru"}
# These are words or names too: they count next to a city, or in capitals after "from" and "to".
WORDS_TOO = set(
    "del mum cal maa amd cnn cok ded dib gau gop gay idr imf jai nag pat raj sag tir vga".split()
)
NO_WORDS = {"del", "mum", "cal"}
SPELLINGS = {
    "Delhi": "dehli dilli delhii dilhi",
    "Mumbai": "mumbay mumbia mumabi bombai",
    "Bengaluru": "banglore bangalor bangluru bengalore bengluru",
    "Hyderabad": "hydrabad hyderbad hydreabad",
    "Ahmedabad": "ahemdabad ahmadabad ahmedbad ahemadabad",
    "Chennai": "chenai chennei",
    "Kolkata": "kolkatta kolkota calcuta",
    "Jaipur": "jaypur jaipure",
    "Lucknow": "luckhnow lucknaw",
    "Guwahati": "guwahti gowhati",
}
NAME_OF = CODES | {wrong: city for city, wrongs in SPELLINGS.items() for wrong in wrongs.split()}


def _any(words: Iterable[str]) -> str:
    """One of these words, the longest first."""
    return "|".join(r"\W+".join(w.split()) for w in sorted(words, key=len, reverse=True))


IN_INDIA = [name for name, (code, _) in KNOWN.items() if code not in ABROAD]
CITY = _any(IN_INDIA)
BOTH_WAYS = r"<[-=]*>|\u2194|\u21c4"
# What can stand between two cities. "And", "&" and "or" are not here: then the app asks.
BETWEEN = (
    rf"(?:\s*(?:{BOTH_WAYS}|[-=]*>|[-\u2013\u2014\u2192|/:,]|\u2708\ufe0f?|\.\.+|to|2)\s*"
    r"|\s+(?:too|t|towards|till|into|for|se)\s+|\s+)"
)
# "In Panaji, Goa" and "to Goa, Mumbai" do not say from where to where.
START = "".join(
    rf"(?<!\b{word} )"
    for word in "to in at or of near via and not like than visit through except".split()
)


def _chain(place: str, between: str = BETWEEN) -> str:
    """Places next to each other: "delhi goa", "DEL-GOI", "delhi goa delhi"."""
    return rf"(?<!\w)(?:{place})(?:{between}(?:{place}))+(?!\w)"


NAMED = re.compile(rf"(?<!\w)(?:{_any(NAME_OF)})(?!\w)", re.I)
NAMES_CHAIN = re.compile(  # not "Hi Raj, Delhi to Goa"
    r"(?<!\bmy )(?<!\bour )(?<!\bwith )(?<!\band )"
    + _chain(f"{CITY}|{_any(NAME_OF)}", BETWEEN.replace(":,", ":")),
    re.I,
)
# In "goa delhi se", Hindi says the start last.
CITY_CHAIN = re.compile(rf"{START}{_chain(CITY)}(?! se\b)", re.I)
A_CITY = re.compile(CITY, re.I)
TERMINAL = re.compile(rf"(?<!\w)({CITY}) (t[1-3]|terminal [1-3])\b([^\n]*)", re.I)
WITH_CODE = re.compile(rf"(?<!\w)({CITY})\s*\(\s*([a-z]{{3}})\s*\)", re.I)  # "Delhi (DEL)"

_IS = r"\s*[:=\u2013-]\s*"
_NEXT = rf"(?=(?:{CITY})(?!\w))"
JOINED_TO = re.compile(rf"\b({CITY})to\s+{_NEXT}", re.I)  # "delhito goa"
TO_JOINED = re.compile(rf"\bto{_NEXT}", re.I)  # "delhi togoa"
FROM = re.compile(
    rf"\b(?:from{_IS}|(?:frm|origin|source|src|ex|dep|departure)(?:{_IS}|\s+)){_NEXT}", re.I
)
TO = re.compile(rf"\b(?:to{_IS}|(?:destination|dest|dst|arr|arrival)(?:{_IS}|\s+)){_NEXT}", re.I)
# These say an end of the trip only when nothing else does: "leaving Goa on the 21st".
MAYBE_FROM = re.compile(
    r"\b(?:start(?:ing)?|leaving|departing|(?:i am|i'm|im|we are|we're|live|living|based) in)"
    rf"(?:{_IS}|\s+){_NEXT}",
    re.I,
)
MAYBE_TO = re.compile(rf"\b(go|going|reach|reaching|arriving|visit|visiting)\s+{_NEXT}", re.I)
A_TRIP = re.compile(
    rf"(?<!\w)((?:(?:{CITY}) )*(?:{CITY}))(?= (?:trip|tour|holiday|vacation)\b)", re.I
)
NO_ORIGIN = re.compile(
    r"(?:[,/&]|\b(?:in|at|near|and|or|like|than|to|of|not|for|via|visit))\s*$", re.I
)


def _names(text: str) -> str:
    """Codes and usual wrong spellings as the names of the cities."""

    def name(m: re.Match[str]) -> str:
        return NAME_OF[m[0].lower()]

    word = text.strip()
    if word.lower() in CODES and (word.isupper() or word.lower() not in WORDS_TOO - NO_WORDS):
        return CODES[word.lower()]  # the answer to "From where?"
    text = re.sub(
        r"\b([A-Z]{3})([A-Z]{3})\b",  # "DELGOI"
        lambda m: f"{m[1]} to {m[2]}" if {m[1].lower(), m[2].lower()} <= CODES.keys() else m[0],
        text,
    )
    text = JOINED_TO.sub(r"\1 to ", TO_JOINED.sub("to ", text))
    text = WITH_CODE.sub(lambda m: m[1] if m[2].lower() in CODES else m[0], text)
    text = NAMES_CHAIN.sub(lambda m: NAMED.sub(name, m[0]), text)
    text = re.sub(
        r"\b((?:from|to|From|To|FROM|TO) )([A-Z]{3})\b",
        lambda m: m[1] + CODES.get(m[2].lower(), m[2]),
        text,
    )
    return NAMED.sub(lambda m: m[0] if m[0].lower() in WORDS_TOO else name(m), text)


def _airports(cities: Iterable[str]) -> set[str]:
    return {KNOWN[plain(city)][0] for city in cities}


def _joined(m: re.Match[str]) -> str:
    """ "delhi > goa" as "delhi to goa". Names of one airport are one place: "leh ladakh"."""
    places = list[str]()
    for city in A_CITY.findall(m[0]):
        if not places or _airports([city]) != _airports(places[-1:]):
            places.append(city)
    if len(places) < 2:
        return m[0]
    return " to ".join(places) + (" round trip" if re.search(BOTH_WAYS, m[0]) else "")


def _ends(text: str) -> str:
    """From where to where, with "from" and "to". The first city of two is the start."""
    text = TERMINAL.sub(r"\1\3; \2", text)
    if len(_airports(left_out(text))) == 2 and len(said_cities(text)) < 2:
        text = CITY_CHAIN.sub(_joined, text)
    text = TO.sub("to ", FROM.sub("from ", text))
    if len(_airports(cities_in(text))) != 2:
        return text
    if "origin_city" not in said_cities(text):
        text = MAYBE_FROM.sub("from ", text)
    if "destination_city" not in said_cities(text):
        text = A_TRIP.sub(r"to \1", MAYBE_TO.sub(r"\1 to ", text))
    ends = said_cities(text)
    if "origin_city" not in ends and (
        to := ends.get("destination_city")
    ):  # "goa trip, 2 pax delhi"
        for city in left_out(text, to)[:1]:
            at = text.index(city)
            if not NO_ORIGIN.search(text[:at]):
                text = f"{text[:at]}from {text[at:]}"
    return text


# --- The numbers and the other words
_TH = "(?:st|nd|rd|th)?"
FIRST = "first second third fourth fifth sixth seventh eighth ninth".split()
ORDINALS = dict(
    zip(
        [
            *FIRST,
            *"tenth eleventh twelfth thirteenth fourteenth fifteenth sixteenth".split(),
            *"seventeenth eighteenth nineteenth twentieth".split(),
            *(f"twenty {n}" for n in FIRST),
            *("thirtieth", "thirty first"),
        ],
        range(1, 32),
        strict=True,
    )
)
LONG_MONTHS = [m for m in MONTHS if len(m) > 5]
SHORT_DAY = "|".join(f"{d[:3]}(?:{d[3:4]}|{d[3:5]})?" for d in WEEKDAYS)
A_UNIT = (
    r"(?:[ap]\.?m|hrs?|hours?|k|kgs?|kms?|lakhs?|nights?|days?|people|persons?|pax|ppl|adults?"
    r"|stars?|stops?|bhk)\b"
)
NO_LIMIT = re.compile(  # "above 10k", "8k to 10k": this is no highest price
    r"(?:[-\u2013~+]|\b(?:above|over|than|from|to|and|between|or|least|min|minimum|around|about|approx"
    r"|plus|rs\.?|inr|usd|spent|paid|earn))\s*$|[\u20b9$\u20ac\u00a3]\s*$",
    re.I,
)


# "10k to 12k", "10k usd"
OTHER_MONEY = re.compile(
    r"\s*(?:(?:-|\u2013|to\b|or\b|and\b)\s*(?:\d[\d,.]* ?(?:k|lakhs?|lacs?)\b|\d{4})"
    r"|[$\u20ac\u00a3]|(?:usd|dollars?|bucks|eur|euros?|gbp|pounds?)\b)",
    re.I,
)


def _before(m: re.Match[str]) -> str:
    """The words before a match. Not the whole text: with many matches, that takes seconds."""
    return m.string[max(0, m.start() - 60) : m.start()]


def _weekday(said: str) -> str:
    return next(d for d in WEEKDAYS if d.startswith(said[:3].lower()))


def _month(m: re.Match[str]) -> str:
    """ "18 janaury" as "18 january"."""
    near = get_close_matches(m["word"].lower(), LONG_MONTHS, 1, 0.85)
    return m[0].replace(m["word"], near[0]) if near else m[0]


def _clock(m: re.Match[str]) -> str:
    """ "after 18:00" as "after 6:00 pm". No limit holds "arriving before noon": it stays."""
    if re.search(r"\b(?:arriv|land|reach|back|return)\w*\s*$", _before(m), re.I):
        return m[0]
    if m[2] is None:
        return f"{m[1]} 12 pm"
    hour = int(m[2])
    return f"{m[1]} {hour % 12 or 12}:{m[3]} {'pm' if hour > 11 else 'am'}"


def _price(m: re.Match[str]) -> str:
    """ "10k" as "rs 10k", which is a highest price."""
    kept = NO_LIMIT.search(_before(m)) or OTHER_MONEY.match(m.string, m.end())
    return m[0] if kept else f"rs {m[0]}"


Write = str | Callable[[re.Match[str]], str]
_ORDINAL = _any(ORDINALS)
SHORT: list[tuple[str, Write]] = [
    # the day
    (rf"\b({MONTH})(\d{{1,2}})(?!\d)", r"\1 \2"),
    (rf"(?<![\d/])(\d{{1,2}})/(\d{{1,2}})(?= ?{MONTH}\b)", r"\1 to \2"),
    (rf"\b(\d{{1,2}}{_TH}) ?& ?(?=\d{{1,2}}{_TH} ?{MONTH}\b)", r"\1 and "),
    (
        r"(?<![\w.,/:\u20b9-])(?<!at )(?<!after )(?<!before )(?<!by )(?<!rated )(?<!rating )"
        r"(?:(?P<a>\d{1,2})[-.](?P<b>0[1-9])|(?P<c>1[3-9]|2\d|3[01])[-.](?P<d>1[0-2]|[1-9]))"
        rf"(?![\w/:%*-]|\.\d| ?(?:{A_UNIT}|{MONTH}\b))",
        lambda m: f"{m['a'] or m['c']}/{int(m['b'] or m['d']):02}",
    ),
    (rf"(?<!\w)({CITY}) (?=\d{{1,2}}/\d{{1,2}}(?![\d/]| ?{A_UNIT}))", r"\1 on "),
    (rf"\b({_ORDINAL})(?= (?:of )?{MONTH}\b)", lambda m: str(_number(m[1]))),
    (rf"\b({MONTH}) ({_ORDINAL})\b", lambda m: f"{m[1]} {_number(m[2])}"),
    (rf"\b\d{{1,2}}{_TH} ?(?P<word>[a-z]{{6,10}})\b", _month),
    (r"\b(?P<word>[a-z]{6,10}) \d{1,2}\b", _month),
    (r"\b(?:tmrw|tmr|tmw|tmrow|tommorow|tomorow|tommorrow|2moro|2morrow|kal)\b", "tomorrow"),
    (
        r"(?-i:(?<!with )(?<!and )(?<!for )(?<!my )\btom\b)(?! (?:and|is|will|has|wants|can)\b)",
        "tomorrow",
    ),
    (r"\bnxt\b", "next"),
    (
        rf"\b({SHORT_DAY}) ?(?:-|\u2013|to|till) ?({SHORT_DAY})\b",
        lambda m: f"{_weekday(m[1])} to {_weekday(m[2])}",
    ),
    (
        rf"(\b(?:on|this|next|coming|till|until|back|return) |(?<!\w)(?:{CITY}) |^)({SHORT_DAY})\b"
        r"(?! (?:and|in|cream|rise|set|sand|sea|beach)\b)",
        lambda m: m[1] + _weekday(m[2]),
    ),
    (rf"\b({SHORT_DAY})(?= (?:{OF_DAY}|morn|eve)\b)", lambda m: _weekday(m[1])),
    # the travellers and the nights
    (r"(?<![\w.])(\d{1,2}) ?a ?\+? ?(\d{1,2}) ?c(?:h|hd)?\b", r"\1 adults \2 child"),
    (
        rf"(?<![\w.+])([1-9]) ?\+ ?([1-4])(?![\w+*.%]| ?{A_UNIT}| (?:offer|deal|free)\b)",
        r"\1 adults \2 child",
    ),
    (rf"(?<![\w.])x ?([1-9])\b(?! ?{A_UNIT})", r"\1 people"),
    (
        r"(?<![\w.,/])(\d{1,3})(?=(?:pax|ppl|people|persons?|adults?|nights?|nites?|days?|tickets?"
        r"|kids?|child(?:ren)?|guests?|log|din)\b)",
        r"\1 ",
    ),
    (r"\bppl\b", "people"),
    (r"\bnite(s?)\b", r"night\1"),
    (r"(?<![\w.])(\d{1,2}) ?n ?[/&,+-]? ?\d{1,2} ?d\b", r"\1 nights"),
    (r"(?<![\w.])\d{1,2} ?d ?[/&,+-]? ?(\d{1,2}) ?n\b", r"\1 nights"),
    (r"(?<![\w.])(\d{1,2}) ?n\b(?!['./])", r"\1 nights"),
    # the money
    (r"(\d)( ?k)? ?(?:/ ?n(?:ight)?|p/?n|per nite)\b", r"\1\2 per night"),
    (r"(?<![\w.,\u20b9])(\d[\d,]*) (?:(?:rs|rupees) )?budget\b", r"budget \1"),
    (r"(?<![\w.,])\d+(?:\.\d+)? ?(?:k|lakhs?|lacs?)\b", _price),
    # the flight
    (r"\b(?:flts?|flites?|fligts?|flghts?|filghts?)\b", "flight"),
    (
        r"\b(after|before|by) (?:noon\b"
        r"|(0\d|1\d|2[0-3]):([0-5]\d)(?: ?(?:hrs?|hours|h)\b)?(?! ?[ap]\.?m))",
        _clock,
    ),
    (rf"\b({A_DAY},? (?:(?:in the|early|late) )?)(?:morn|mrng)\b", r"\1morning"),
    (rf"\b({A_DAY},? (?:(?:in the|early|late) )?)eve\b", r"\1evening"),
    (rf"\b({A_DAY},? )(?:early|late) (?={OF_DAY}\b)", r"\1"),
    (r"\b(?:morn|mrng)(?= flights?\b)", "morning"),
    (r"\beve(?= flights?\b)", "evening"),
    (r"\b(?:0|zero)[- ]?stops?\b", "nonstop"),
    (r"\b(?:one ?way|1[- ]?way)\b", "one way"),
    (r"\b(?:rt|r/t|round ?trip|up ?(?:and |& ?|n )?down)\b", "round trip"),
    # the hotel
    (r"\bhtl(s?)\b", r"hotel\1"),
    (r"(?<![\w.])([1-5]) ?\*(?!\w)", r"\1 star"),
    (r"\bw/o\b", "without"),
    (r"\bw/ ?(?=\w)", "with "),
    (r"\bwith (?=(?:a )?(?:hotels?|flights?|stay) \d)", "and "),  # "with hotel 18-21 jan"
]
# A longer text is no short message, and 2,000 characters of "2+1" would take 0.4 seconds.
SHORT_MESSAGE = 600
WRITTEN_OUT = [(re.compile(pattern, re.I), write) for pattern, write in SHORT]
PACKAGE = re.compile(r"(?:\b(?:holiday|tour|travel) )?\b(?:package|pkg)s?\b", re.I)


def _package(m: re.Match[str]) -> str:
    no = r"(?:n't|\b(?:no|not|dont|without|avoid|never))\b[^.,;!?\n]*$"
    return m[0] if re.search(no, _before(m), re.I) else "flight and hotel"


def _number(ordinal: str) -> int:
    return ORDINALS[" ".join(re.findall(r"[a-z]+", ordinal.lower()))]


def _years(text: str, today: date) -> str:
    """ "180127" as "18/01/27", "18 jan 27" as "18 jan 2027": only a year that a trip can have."""
    year = f"(?:20)?({today.year % 100}|{today.year % 100 + 1})"
    text = re.sub(
        r"(?<![\d.,\u20b9])(?<!rs )(?<!budget )(?<!under )"
        rf"(0[1-9]|[12]\d|3[01])(0[1-9]|1[0-2]){year}(?![\d,.])",
        r"\1/\2/\3",
        text,
    )
    return re.sub(
        rf"\b(\d{{1,2}}{_TH}[ -]?{MONTH})[ '\u2019-]+{year}\b"
        rf"(?! ?(?:[-/:]|{A_UNIT}|{MONTH}))",
        r"\1 20\2",
        text,
        flags=re.I,
    )


def spell_out(message: str, today: date) -> str:
    """A message with its short forms written out. Words that the user wrote out do not change."""
    if len(message) > SHORT_MESSAGE:
        return message
    text = _years(_ends(_names(message)), today)
    for pattern, write in WRITTEN_OUT:
        text = pattern.sub(write, text)
    if not re.search(r"\bhotels?\b", text, re.I):
        text = PACKAGE.sub(_package, text)
    return text


def typo_next_to(city: str, text: str) -> tuple[str, bool] | None:
    """ "gao" of "delhi gao 18 jan", and whether it comes after the city."""
    word, city = r"([a-z]{3,12})", re.escape(city)
    for pattern, after in (
        (rf"(?<!\w){city}{BETWEEN}{word}", True),
        (rf"{word}{BETWEEN}{city}", False),
    ):
        for m in re.finditer(rf"\b{pattern}\b", text, re.I):
            if m[1].lower() not in SMALL_TALK and near_city(m[1]):
                return m[1], after
    return None


def near_city(name: str) -> str | None:
    """The city that a wrong name can mean: "Did you mean Delhi?"."""
    said = plain(name)
    near = get_close_matches(said, IN_INDIA, 1, 0.8) if len(said) > 3 else []
    near = near or [c for c in IN_INDIA if sorted(c) == sorted(said)]  # "gao"
    return SPELLED[near[0]] if near else None

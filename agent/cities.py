"""The airport code of a city, by the names that people use for it. This table answers first: the
place service is not documented, and it read "Goa" as Genoa and "Gurgaon" as Tel Aviv."""

from __future__ import annotations

import re
import unicodedata

from agent.dates import MONTHS, WEEKDAYS

# Code -> the names, the official one first. Checked with the place service on 2026-12-17.
NAMES = {
    # India
    "AGR": "Agra",
    "AJL": "Aizawl",
    "AMD": "Ahmedabad, Amdavad, Gandhinagar",
    "ATQ": "Amritsar",
    "AYJ": "Ayodhya, Faizabad",
    "BBI": "Bhubaneswar, Bhubaneshwar, Puri",
    "BDQ": "Vadodara, Baroda",
    "BHJ": "Bhuj",
    "BHO": "Bhopal",
    "BLR": "Bengaluru, Bangalore",
    "BOM": "Mumbai, Bombay, Navi Mumbai, Thane",
    "CCJ": "Kozhikode, Calicut",
    "CCU": "Kolkata, Calcutta, Howrah",
    "CJB": "Coimbatore, Ooty",
    "CNN": "Kannur, Cannanore",
    "COK": "Kochi, Cochin, Ernakulam, Munnar",
    "DBR": "Darbhanga",
    "DED": "Dehradun, Dehra Dun, Rishikesh, Haridwar, Mussoorie",
    "DEL": "New Delhi, Delhi, Gurgaon, Gurugram, Noida, Faridabad, Ghaziabad",
    "DHM": "Dharamsala, Dharamshala, McLeod Ganj",
    "DIB": "Dibrugarh",
    "DMU": "Dimapur",
    "GAU": "Guwahati, Gauhati",
    "GOI": "Goa, Panaji, Panjim",
    "GOP": "Gorakhpur",
    "GWL": "Gwalior",
    "HBX": "Hubli, Hubballi",
    "HJR": "Khajuraho",
    "HYD": "Hyderabad, Secunderabad",
    "IDR": "Indore",
    "IMF": "Imphal",
    "ISK": "Nashik, Nasik",
    "IXA": "Agartala",
    "IXB": "Bagdogra, Siliguri, Darjeeling",
    "IXC": "Chandigarh, Mohali",
    "IXD": "Prayagraj, Allahabad",
    "IXE": "Mangalore, Mangaluru",
    "IXG": "Belgaum, Belagavi",
    "IXJ": "Jammu",
    "IXL": "Leh, Ladakh",
    "IXM": "Madurai",
    "IXR": "Ranchi",
    "IXS": "Silchar",
    "IXU": "Aurangabad, Chhatrapati Sambhajinagar",
    "IXZ": "Port Blair, Sri Vijaya Puram, Andaman",
    "JAI": "Jaipur",
    "JDH": "Jodhpur",
    "JGA": "Jamnagar",
    "JLR": "Jabalpur",
    "JSA": "Jaisalmer",
    "KLH": "Kolhapur",
    "KNU": "Kanpur, Cawnpore",
    "KUU": "Bhuntar Kullu, Kullu, Manali",
    "LKO": "Lucknow",
    "MAA": "Chennai, Madras",
    "MYQ": "Mysore, Mysuru",
    "NAG": "Nagpur",
    "PAT": "Patna",
    "PNQ": "Pune, Poona",
    "PNY": "Pondicherry, Puducherry, Pondy",
    "RAJ": "Rajkot",
    "RJA": "Rajahmundry",
    "RPR": "Raipur",
    "SAG": "Shirdi",
    "SHL": "Shillong",
    "SLV": "Simla, Shimla",
    "STV": "Surat",
    "SXR": "Srinagar",
    "TIR": "Tirupati",
    "TRV": "Thiruvananthapuram, Trivandrum",
    "TRZ": "Tiruchirappalli, Trichy, Tiruchi",
    "UDR": "Udaipur",
    "VGA": "Vijayawada",
    "VNS": "Varanasi, Banaras, Benares, Kashi",
    "VTZ": "Visakhapatnam, Vizag",
    "GAY": "Gaya",
    "PGH": "Pantnagar",
    # Short and old names elsewhere
    "BJS": "Beijing, Peking",
    "DPS": "Denpasar (Bali), Denpasar, Bali",
    "IEV": "Kyiv, Kiev",
    "LAS": "Las Vegas, Vegas",
    "LAX": "Los Angeles, LA",
    "MLE": "Male, Maldives",
    "NYC": "New York, NYC, New York City",
    "PHL": "Philadelphia, Philly",
    "RGN": "Yangon, Rangoon",
    "SFO": "San Francisco, SF",
    "SGN": "Ho Chi Minh City, Saigon",
    "WAS": "Washington, Washington DC, Washington D.C., DC",
}
ABROAD = {"BJS", "DPS", "IEV", "LAS", "LAX", "MLE", "NYC", "PHL", "RGN", "SFO", "SGN", "WAS"}


def plain(name: str) -> str:
    """A name with no accents, signs or capitals: "Washington, D.C." is "washington d c"."""
    text = unicodedata.normalize("NFKD", name.lower())
    return " ".join(re.findall(r"[a-z0-9]+", "".join(c for c in text if c.isascii())))


KNOWN = {
    plain(name): (code, names.split(", ")[0])
    for code, names in NAMES.items()
    for name in names.split(", ")
}
# Places that people name, with no airport of their own for most flights: where the flight goes. The
# plan says it. Most are the nearest city of the table (GeoNames, 2026-12-28).
TOWNS = {
    "BDQ": "Kevadia",
    "BHO": "Pachmarhi",
    "BOM": "Alibaug, Alibag, Matheran",
    "CCJ": "Wayanad",
    "CCU": "Digha",
    "CJB": "Ooty",
    "CNN": "Coorg, Kodagu, Madikeri",
    "COK": "Munnar, Alleppey, Alappuzha, Kumarakom, Thekkady",
    "DED": "Rishikesh, Haridwar, Mussoorie, Lansdowne",
    "DEL": "Mathura, Vrindavan",
    "DHM": "McLeod Ganj, Dalhousie",
    "GAY": "Bodh Gaya, Bodhgaya",
    "GOI": "Gokarna, Malvan",
    "HBX": "Hampi, Hospet",
    "IDR": "Ujjain",
    "IXB": "Darjeeling, Gangtok, Kalimpong, Pelling",
    "IXC": "Kasauli",
    "IXE": "Udupi, Chikmagalur, Chikkamagaluru",
    "IXM": "Kodaikanal, Rameswaram, Rameshwaram",
    "JAI": "Pushkar, Ajmer, Ranthambore, Sawai Madhopur",
    "JGA": "Dwarka",
    "KUU": "Manali, Kasol",
    "MAA": "Mahabalipuram",
    "PGH": "Nainital, Jim Corbett, Ramnagar, Almora, Mukteshwar",
    "PNQ": "Lonavala, Khandala, Mahabaleshwar, Panchgani, Lavasa",
    "SXR": "Gulmarg, Pahalgam, Sonamarg, Sonmarg",
    "TRV": "Kovalam, Varkala, Kanyakumari",
    "UDR": "Mount Abu",
}
AIRPORT_OF = {
    plain(town): KNOWN[plain(NAMES[code].split(", ")[0])]
    for code, towns in TOWNS.items()
    for town in towns.split(", ")
}
KNOWN |= AIRPORT_OF
# How the tables write each name of KNOWN: "pune" is Pune
SPELLED = {
    plain(name): name for names in [*NAMES.values(), *TOWNS.values()] for name in names.split(", ")
}


def known_city(said: str) -> tuple[str, str] | None:
    """The code and the official name. "Goa, India" is Goa, but "Goa, Brazil" is not known here."""
    town, _, country = said.partition(",")
    if plain(country) in ("", "india", "in"):
        said = town
    return KNOWN.get(plain(said))


CITY = "|".join(r"\W+".join(key.split()) for key in sorted(KNOWN, key=len, reverse=True))
CITY = rf"({CITY})(?!\w)"
WORDS_TOO = {"male", "la", "dc", "sf"}
# "return from Goa" is no origin, and "change the departure city to Delhi" is no destination.
FROM_TO = {
    "origin_city": rf"(?<!return )(?<!back )\bfrom {CITY}|\b{CITY}(?: to |-)(?={CITY})"
    rf"|\b{CITY} se\b",  # Hindi: "delhi se goa"
    "destination_city": rf"(?<!city )\bto {CITY}",
}


def said_cities(message: str) -> dict[str, str]:
    """The cities in "from Bombay to Goa", for when the model misses them. On SGD's flight turns the
    same rule, with the cities of SGD, was right in 1,601 of 1,631. Two origins give none."""
    found = {}
    for slot, pattern in FROM_TO.items():
        said = {m[1] or m[2] or m[4]: None for m in re.finditer(pattern, message, re.IGNORECASE)}
        if len(said) == 1:
            found[slot] = next(iter(said))
    return found


# A city that is no end of the trip: "I live in Pune", "instead of Goa"
ASIDE = (
    r"\b(?:live|living|based|am|are|i'm|we're|instead of|rather than|than|like)"
    rf"(?: in| at| near)? {CITY}"
)
VIA = rf"\b(?:via|through|(?:layovers?|stops?|stopovers?|change) (?:in|at)) {CITY}"


def ways_through(message: str) -> list[str]:
    """ "via Mumbai", in the words of the user. No source says where a flight stops."""
    out = []
    for m in re.finditer(VIA, message, re.IGNORECASE):
        no = re.search(
            r"(?:\b(?:no|not|avoid|without)|n't)\b[^.,;!?]*$", message[: m.start()], re.I
        )
        out.append(f"not {m[0]}" if no else m[0])
    return out


def left_out(message: str, *ends: str) -> list[str]:
    """The cities of a message that are not one of `ends`: by their airport, so Panjim is Goa."""
    codes = {known[0] for end in ends if (known := known_city(end))}
    text = re.sub(f"{ASIDE}|{VIA}", " ", message, flags=re.IGNORECASE)
    return [c for c in cities_in(text) if KNOWN[plain(c)][0] not in codes]


def legs(message: str) -> list[tuple[str, str]]:
    """Each way that the message names: Delhi to Goa and Goa to Delhi for "Delhi-Goa-Delhi"."""
    found = re.finditer(rf"\b{CITY}(?: to | se |-)(?={CITY})", message, re.IGNORECASE)
    return [(m[1], m[2]) for m in found]


def ends_in(message: str) -> set[str]:
    """The official names of all cities from or to which the message goes. One trip has two."""
    found = [m for p in FROM_TO.values() for m in re.finditer(p, message, re.IGNORECASE)]
    return {known[1] for m in found if (known := known_city(m[1] or m[2] or m[4]))}


# Words after "to", "in" and "from" that are no name of a city
NO_CITY = (
    "the an any my our your this that these those here there home somewhere anywhere some all both "
    "now then today tonight tomorrow next last early late mid noon morning afternoon evening night "
    "work office airport hotel hotels flight flights abroad beach beaches mountains hills sea "
    "advance total general budget business economy first walking central city town downtown north "
    "south east west old new me you us him her them where which what when one two three four five "
    "six seven eight nine ten eleven twelve relax celebrate chill meet see visit enjoy attend "
    "explore spend have stay get work party surf swim rest find book travel take eat shop watch "
    "play learn join make show look check compare start leave return come reach fly"
).split()
_NEW = rf"(?!{CITY})(?!(?:{'|'.join([*NO_CITY, *MONTHS, *WEEKDAYS])})\b)(?P<name>[a-z]{{3,}})"
# "Mumbai to Dubai", but not "a hotel in Goa to unwind"
TO_NEW = re.compile(
    rf"(?<!\bin )(?<!\bat )(?<!\bto )(?<!\bvisit )\b{CITY} to {_NEW}", re.IGNORECASE
)
GO_TO_NEW = re.compile(
    rf"\b(?:go|going|fly|flying|travel|travelling|trip|flights?|tickets?) to {_NEW}", re.IGNORECASE
)
STAY_IN_NEW = re.compile(
    rf"\b(?:hotels?|resorts?|hostels?|rooms?|stay|accommodation) in {_NEW}", re.IGNORECASE
)
FROM_NEW = re.compile(rf"\bfrom {_NEW}", re.IGNORECASE)


def new_name(pattern: re.Pattern[str], message: str) -> tuple[str, str] | None:
    """The name that the table does not have, and the known city before it (TO_NEW) or ""."""
    if not (m := pattern.search(message)):
        return None
    both = re.match(r"[A-Z][a-z]+(?: [A-Z][a-z]+)+", message[m.start("name") :])  # "Abu Dhabi"
    return both[0] if both else m["name"], m[1] if pattern is TO_NEW else ""


def cities_in(message: str) -> list[str]:
    """Each city of the table in a text, in the words of the user, but not the one in "not Delhi".
    A short name that is also a word ("male", "la") counts only with a capital."""
    found = re.finditer(rf"(?<!\w)(?<!not )(?<!except ){CITY}", message, re.IGNORECASE)
    said = [m[1] for m in found if m[1][0].isupper() or plain(m[1]) not in WORDS_TOO]
    return list(dict.fromkeys(said))

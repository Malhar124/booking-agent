"""The airport code of a city, by the names that people use for it. This table answers first: the
place service is not documented, and it read "Goa" as Genoa and "Gurgaon" as Tel Aviv."""

from __future__ import annotations

import re
import unicodedata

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


def known_city(said: str) -> tuple[str, str] | None:
    """The code and the official name. "Goa, India" is Goa, but "Goa, Brazil" is not known here."""
    town, _, country = said.partition(",")
    if plain(country) in ("", "india", "in"):
        said = town
    return KNOWN.get(plain(said))


_NAME = "|".join(r"\W+".join(key.split()) for key in sorted(KNOWN, key=len, reverse=True))
_NAME = rf"({_NAME})(?!\w)"
WORDS_TOO = {"male", "la", "dc", "sf"}
# "return from Goa" is no origin, and "change the departure city to Delhi" is no destination.
FROM_TO = {
    "origin_city": rf"(?<!return )(?<!back )\bfrom {_NAME}|\b{_NAME}(?: to |-)(?={_NAME})"
    rf"|\b{_NAME} se\b",  # Hindi: "delhi se goa"
    "destination_city": rf"(?<!city )\bto {_NAME}",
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


def cities_in(message: str) -> list[str]:
    """Each city of the table in a text, in the words of the user, but not the one in "not Delhi".
    A short name that is also a word ("male", "la") counts only with a capital."""
    found = re.finditer(rf"(?<!\w)(?<!not )(?<!except ){_NAME}", message, re.IGNORECASE)
    said = [m[1] for m in found if m[1][0].isupper() or plain(m[1]) not in WORDS_TOO]
    return list(dict.fromkeys(said))

"""Does a reply say only what is known? Code reads the finished text, whoever wrote it.

Three checks: each amount, date, time and number is a fact or was calculated from facts; each name
is in the facts or in the words of the user; and each wish that is not met or not checked is stated.
`clean` reads each sentence that the page shows, and takes out the ones that fail.
shortcut: English text, and numbers in digits: "three nights" is not read. A true amount in the
wrong place, the price of the hotel for the flight, is not found: a model that writes text needs
that check first. A name is a word with a capital that is not in WORDS, so a new template can need
a new word there: it is refused until then.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from copy import deepcopy
from datetime import date

from agent import india
from agent.cities import known_city
from agent.dates import MONTHS, WEEKDAYS, month_days
from agent.money import digits
from agent.travel import Offer
from agent.trip import Trip
from agent.verify import Plan, after, hotel_tax, total

SITES = ("Aviasales", "Google Flights", "Google Hotels", "Booking.com", "IRCTC")
# Words that can have a capital and are no name.
WORDS = {*MONTHS, *WEEKDAYS} | set(
    "a an and at back because but cannot class did economy business premium first flight flights "
    "found for from hotel hotels i if in it its live no nothing on only one please plan price that "
    "the there they this to total we wi-fi with you your adult nonstop not another each all "
    "booking its leave see take train without".split()
)
DOUBT = "This plan does not meet each of your limits."  # in place of a lead that fails
NO = re.compile(r"\b(?:no|not|nothing|cannot|without)\b|n't", re.I)
MONEY = re.compile(
    r"(?:₹|\brs\.?|\binr\b)\s*(?P<a>\d[\d,]*(?:\.\d+)?)"
    r"|(?P<b>\d[\d,]*(?:\.\d+)?)\s*(?:₹|rupees?\b|rs\b|inr\b|/-)",
    re.I,
)
TIME = re.compile(r"\b(\d{1,2}):(\d\d)\b")
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
WEEKDAY = rf"\b({'|'.join(WEEKDAYS)})\b"
NAME = re.compile(r"\b[A-Z][\w'’-]*")


def _numbers(text: str) -> set[float]:
    return {float(n.replace(",", "")) for n in NUMBER.findall(text)}


class Known:
    """The values that a reply about this plan may have."""

    def __init__(self, trip: Trip, plan: Plan) -> None:
        self.money: set[float] = {float(n) for n in plan.limits}
        self.counts: set[float] = {float(trip.travellers), float(trip.rooms)}
        self.days: dict[tuple[int, int], str] = {}  # (month, day) -> its weekday
        self.leave: set[str] = set()  # the weekdays to take off
        self.times: set[str] = set()
        self.names: set[str] = {*SITES, *(link.site for link in plan.links)}
        self._trip(trip)
        for offer in (plan.flight, plan.hotel):
            if offer:
                self._offer(offer)
        # Calculated again: a wrong total in the plan is not a fact.
        cost = total(trip, plan.flight, plan.hotel)
        tax = hotel_tax(trip, plan.hotel)
        self.money |= {float(n) for n in (tax, cost) if n is not None}
        if cost is not None and trip.budget_inr:
            self.money.add(float(cost - int(trip.budget_inr.value)))

    def _day(self, iso: str) -> None:
        day = date.fromisoformat(iso)
        self.days[day.month, day.day] = f"{day:%A}".lower()

    def _name(self, name: str) -> None:
        self.names.add(name)
        if known := known_city(name):
            self.names.add(known[1])

    def _trip(self, trip: Trip) -> None:
        for key, fact in {**dict(trip), **trip.must}.items():
            value = getattr(fact, "value", None)
            if value is None or isinstance(value, bool):
                continue
            if key in ("budget_inr", "max_fare", "max_night"):
                self.money.add(float(value))
            elif key in ("date_from", "date_to"):
                self._day(str(value))
            elif key in ("leave_after", "leave_before"):
                self.times.add(str(value))
            elif isinstance(value, int | float):
                self.counts.add(float(value))
            else:
                self._name(str(value))
        for name in trip.avoided:
            self._name(name)
        for wish in trip.prefer:  # in the words of the user, with its names and numbers
            self.names.add(str(wish.value))

    def _offer(self, offer: Offer) -> None:
        option = offer.option
        self.counts |= {float(n) for n in (offer.nights, offer.stops, offer.stars) if n is not None}
        for key in ("price", "price_per_night"):
            self.money |= _numbers(option.get(key, "").split(" for ")[0])
        if offer.price is not None:
            self.money.add(float(offer.price))
        for key in ("rating", "number_stops", "return_stops"):
            self.counts |= _numbers(option.get(key, ""))
        for key in ("outbound_departure_time", "inbound_departure_time"):
            self.times.add(option.get(key, ""))
        self._day(offer.day)
        self._day(after(offer.day, offer.nights))
        for key in ("hotel_name", "site", "origin_airport", "destination_airport"):
            self.names.add(option.get(key, ""))
        self.names |= {*offer.airlines, *option.get("airlines", "").split(" / "), offer.seller}

    def plus(self, money: set[float], *offers: Offer) -> Known:
        """Also the facts of another option."""
        more = deepcopy(self)
        more.money |= money
        for offer in offers:
            more._offer(offer)
        return more

    def only(self, day: date) -> Known:
        """One date that is not about the trip, and no number of the trip."""
        more = deepcopy(self)
        more.days, more.counts, more.money, more.times = {}, set(), set(), set()
        more._day(day.isoformat())
        return more

    def holiday(self, day: date) -> Known:
        more = self.only(day)
        more.names.add(india.HOLIDAYS[day])
        if free := india.long_weekend(day):
            more.counts = {float(free.days)}
            more.leave = {f"{d:%A}".lower() for d in free.leave}
        return more

    def train(self, journey: str) -> Known:
        more = self.only(india.train_opens(journey))
        more.times = {"08:00"}
        return more


def _facts(text: str, known: Known) -> Iterator[str]:
    """What the text says and no fact proves."""
    rest = text
    # The longest name first: "Goa" is also in "Goa Beach Resort", and a name can have a number.
    for name in sorted(filter(None, known.names), key=len, reverse=True):
        rest = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", "·", rest, flags=re.I)
    for name in NAME.findall(rest):
        if name.lower() not in WORDS:
            yield f"the name {name}"
    rest = digits(rest.lower())
    for m in MONEY.finditer(rest):
        if float((m["a"] or m["b"]).replace(",", "")) not in known.money:
            yield f"the amount {m[0].strip()}"
    rest = MONEY.sub("·", rest)
    for day, said in month_days(rest).items():
        if day not in known.days:
            yield f"the date {said}"
        dated = rf"(?:{WEEKDAY},? )?{re.escape(said)}"
        for m in re.finditer(dated, rest):
            if m[1] and m[1] != known.days.get(day):
                yield f"the weekday of {said}"
        rest = re.sub(dated, "·", rest)
    for name in re.findall(WEEKDAY, rest):
        if name not in {*known.days.values(), *known.leave}:
            yield f"the weekday {name}"
    for m in TIME.finditer(rest):
        if f"{int(m[1]):02}:{m[2]}" not in known.times:
            yield f"the time {m[0]}"
    for n in sorted(_numbers(TIME.sub("·", rest)) - known.counts):
        yield f"the number {n:g}"


def _wishes(text: str, plan: Plan) -> Iterator[str]:
    sentences = re.split(r"(?<=[.?!])\s|\n", text)
    for c in plan.checks:
        if c.result == "met":
            continue
        wish = c.wish.removeprefix("a ") if c.wish in ("a flight", "a hotel") else c.wish
        said = [s for s in sentences if re.search(rf"(?<!\w){re.escape(wish)}(?!\w)", s, re.I)]
        if not any(NO.search(s) for s in said):
            yield f"it does not say that this is {c.result}: {c.wish}"
        elif wish == c.wish and not all(NO.search(s) for s in said):
            yield f"it says that this is met: {c.wish}"


def check(text: str, trip: Trip, plan: Plan) -> list[str]:
    """What is wrong with this reply about the plan. Empty: each claim has a source."""
    return [*_facts(text, Known(trip, plan)), *_wishes(text, plan)]


# --- What the page shows --------------------------------------------------------------------------


def _amounts(text: str) -> set[float]:
    return {
        float((m["a"] or m["b"]).replace(",", "")) for m in MONEY.finditer(digits(text.lower()))
    }


def _others(trip: Trip, offers: list[Offer]) -> list[tuple[int, list[Offer]]]:
    """What each other choice costs, and its parts. For fewer nights, a hotel keeps its price."""
    flights = [o for o in offers if o.kind == "flight"] if trip.wants_flight else []
    hotels = [o for o in offers if o.kind == "hotel"] if trip.hotel else []
    out = []
    for f in [*flights, None]:
        for h in [*hotels, None]:
            if f and h:
                if f.day != h.day:
                    continue
                h = h.model_copy(update={"nights": f.nights})
            parts = [o for o in (f, h) if o]
            cost = total(trip, f, h)
            if cost is None and len(parts) == 1:
                cost = parts[0].price
            if cost is not None:
                out.append((cost, parts))
    return out


def _true(text: str, proofs: Iterable[Known]) -> bool:
    return any(not [*_facts(text, known)] for known in proofs)


def clean(trip: Trip, plan: Plan, offers: list[Offer], asked: Offer | None = None) -> list[str]:
    """Take out each sentence that is not proved, before the page shows it, and say where they were.
    The proof is the plan and one other choice of these offers at most: true facts of two hotels can
    make a false sentence. `asked`: the flight whose live price the user asked for."""
    others = _others(trip, offers)
    wrong = []
    for p in (plan, *plan.others):
        known = Known(trip, p)
        cost = total(trip, p.flight, p.hotel)

        def choices(text: str, known: Known = known, cost: int | None = cost) -> Iterator[Known]:
            yield known
            said, sign = _amounts(text), -1 if "save" in text else 1
            for other, parts in others:
                money = {float(other)} | (set() if cost is None else {float(sign * (other - cost))})
                if money & said:
                    yield known.plus(money, *parts)

        def tips(text: str, known: Known = known, p: Plan = p) -> Iterator[Known]:
            # shortcut: a tip names no year, so the same holiday of another year also proves it:
            # compare the year when there is a second file of holidays.
            yield known
            yield from (known.holiday(d) for d, name in india.HOLIDAYS.items() if name in text)
            if part := p.flight or p.hotel:
                yield known.train(part.day)

        def live(text: str, known: Known = known) -> Iterator[Known]:
            base = known.plus(set(), asked) if asked else known
            yield base
            yield from (base.plus(set(), o) for o in offers if o.price in _amounts(text))

        if check(p.text, trip, p):
            wrong.append("the text")  # the page does not show it: only say so
        if not _true(p.lead, [known]):
            p.lead = DOUBT if p.missed else ""
            wrong.append("the lead")
        if p.news and not _true(p.news, live(p.news)):
            p.news = ""
            wrong.append("the news")
        for place, proof in (
            ("notes", choices),
            ("ways", choices),
            ("trades", choices),
            ("tips", tips),
        ):
            told: list[str] = getattr(p, place)
            kept = [s for s in told if _true(s, proof(s))]
            if kept != told:
                setattr(p, place, kept)
                wrong.append(f"the {place}")
        if p.total is not None:
            sums = {p.total, cost, sum(line.amount for line in p.lines)}
            if len(sums) > 1 or p.tax != hotel_tax(trip, p.hotel):
                p.total, p.tax, p.lines = None, None, []
                wrong.append("the total")
    return wrong

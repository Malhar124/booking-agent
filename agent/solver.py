"""Choose the best whole plan from the offers of a run. Pure code: no network and no model.

It checks every pair of a flight and a hotel for the same days, removes those that break a limit,
and gives each other pair a score: the total in rupees, and what each lack is worth to the user.
The seller, the source and the link of an offer are removed before any rule sees it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from math import inf

from agent.travel import Offer
from agent.trip import Trip
from agent.verify import Link, Plan, make_plan, rupees, say, total, verify

DAYS = 3  # how many days get a paid hotel search
UNRATED = 3.0  # what a hotel with no rating counts as
LOST = ("a flight", "a hotel")  # a part that is not there is no limit that a pair breaks
MIN_SAVING, MIN_SHARE = 500, 0.05  # a smaller saving is not worth a line
MIN_RATING_STEP = 0.3
TRADES = 2


@dataclass(frozen=True)
class Pair:
    flight: Offer | None
    hotel: Offer | None
    total: int | None
    broken: tuple[str, ...]  # the limits that it does not meet
    score: float
    over: int  # by how much it passes the budget

    @property
    def minutes(self) -> float:
        return self.flight.minutes if self.flight and self.flight.minutes else inf

    @property
    def order(self) -> tuple[float, float, float, float, str, str]:
        """The best first. A tie: the lower total, the newer price, the shorter time. The day and
        the time only make a tie always end in the same way."""
        f = self.flight
        ends = (f.day, f.time) if f else ("", "")
        read = [o.found or o.fetched_at[:10] for o in (self.flight, self.hotel) if o]
        age = -min((date.fromisoformat(d).toordinal() for d in read if d), default=0)
        return self.score, self.total or inf, age, self.minutes, *ends


@dataclass
class Solution:
    best: Plan
    others: list[Plan] = field(default_factory=list)
    trades: list[str] = field(default_factory=list)
    ways: list[str] = field(default_factory=list)  # what would fit, when nothing does


def flight_score(trip: Trip, flight: Offer) -> float:
    return (flight.price or inf) + trip.cost("stop") * (flight.stops or 0) * trip.travellers


def _hotel_score(trip: Trip, hotel: Offer, missed: int) -> float:
    lack = 5 - (UNRATED if hotel.rating is None else hotel.rating)
    a_night = trip.cost("rating") * lack + trip.cost("wish") * missed
    return round(a_night * trip.rooms * hotel.nights)


def blind(offer: Offer) -> Offer:
    """The offer with nothing that says who gives it or who earns from it."""
    option = {k: v for k, v in offer.option.items() if k not in ("link", "site")}
    return offer.model_copy(update={"seller": "", "source": "", "option": option})


def pairs(trip: Trip, flights: list[Offer], hotels: list[Offer]) -> list[Pair]:
    """Each flight with each hotel for the same day and nights. One part alone when the other is
    not wanted or not found."""
    wishes = {str(f.value) for f in trip.prefer}
    out = []
    ways_there: list[Offer | None] = [*flights] or [None]
    for f in ways_there:
        same = [h for h in hotels if not f or (h.day, h.nights) == (f.day, f.nights)]
        stays: list[Offer | None] = [*same] or [None]
        for h in stays:
            if not f and not h:
                continue
            checks = verify(trip, f, h)
            cost = total(trip, f, h)
            part = f or h
            price = cost if cost is not None else part.price if part and not (f and h) else None
            missed = sum(c.wish in wishes and c.result != "met" for c in checks)
            score: float = inf if price is None else price
            if f:
                score += flight_score(trip, f) - (f.price or 0)
            if h:
                score += _hotel_score(trip, h, missed)
            limit = int(trip.budget_inr.value) if trip.budget_inr else None
            broken = tuple(
                c.wish for c in checks if c.result == "not met" and c.wish not in LOST
            )  # fmt: skip
            over = max(price - limit, 0) if limit is not None and price is not None else 0
            out.append(Pair(f, h, price, broken, score, over))
    # A flight with no hotel is an answer only when no flight has one.
    whole = [p for p in out if p.hotel]
    return whole if whole else out


def shortlist(trip: Trip, flights: list[Offer]) -> list[str]:
    """The days that get a hotel search: of the best, the cheapest and the fastest flight, then the
    next best ones. shortcut: a day with a dear flight and a very cheap hotel is not found, because
    only a paid search knows the hotel prices of a day."""
    if not flights:
        return []
    # The user can change the costs after the search. The same days then need no new paid search.
    trip = trip.model_copy(update={"costs": {}})
    ranked = sorted(flights, key=lambda o: (flight_score(trip, o), o.day))
    first = [ranked[0], min(ranked, key=lambda o: o.price or inf)]
    if any(o.minutes for o in ranked):
        first.append(min(ranked, key=lambda o: o.minutes or inf))
    return list(dict.fromkeys(o.day for o in [*first, *ranked]))[:DAYS]


def solve(
    trip: Trip,
    flights: list[Offer],
    hotels: list[Offer],
    notes: list[str] | None = None,
    links: dict[str, Link] | None = None,
) -> Solution:
    seen = [(blind(o), o) for o in [*flights, *hotels]]
    flights = [b for b, _ in seen[: len(flights)]]
    hotels = [b for b, _ in seen[len(flights) :]]
    real = {id(b): o for b, o in seen}

    def plan(pair: Pair | None, label: str = "") -> Plan:
        parts = (pair.flight, pair.hotel) if pair else (None, None)
        f, h = (real[id(o)] if o else None for o in parts)
        made = make_plan(trip, f, h, notes or [], links)
        made.label = label
        return made

    found = pairs(trip, flights, hotels)
    fit = [p for p in found if not p.broken]
    if not fit:
        near = min(found, key=lambda p: (len(p.broken), p.over, *p.order), default=None)
        return Solution(plan(near), ways=_ways(trip, found))
    best = min(fit, key=lambda p: p.order)
    if best.total is None or len(fit) == 1:
        return Solution(plan(best))
    chosen, labels = [best], ["best overall"]
    others = []

    def show(name: str, key: Callable[[Pair], float]) -> None:
        """Name the winner. When the best plan wins, show the next one, and say that it is next."""
        if key(best) <= min(key(p) for p in fit):
            labels.append(name)
            name = f"next {name}"
        shown = {id(p.flight) for p in chosen} if name.endswith("fastest") else set()
        left = [p for p in fit if p not in chosen and id(p.flight) not in shown]
        if left:
            pick = min(left, key=lambda p: (key(p), *p.order))
            chosen.append(pick)
            others.append(plan(pick, name.capitalize()))

    show("cheapest", lambda p: p.total or inf)
    if best.flight and all(p.minutes < inf for p in fit):  # else nobody knows the fastest one
        show("fastest", lambda p: p.minutes)
    names = ", ".join(labels[:-1]) + (" and " if len(labels) > 1 else "") + labels[-1]
    return Solution(plan(best, names.capitalize()), others, _trades(best, fit))


def _trades(best: Pair, fit: list[Pair]) -> list[str]:
    """What the user gets for one change of the best plan."""
    out = []
    f, h, cost = best.flight, best.hotel, best.total or 0

    def name(o: Offer | None) -> str:
        return o.option["hotel_name"] if o else ""

    if f:
        days = [
            p
            for p in fit
            if p.flight
            and p.flight.day != f.day
            and name(p.hotel) == name(h)
            and (p.flight.stops or 0) <= (f.stops or 0)
        ]
        if days:
            other = min(days, key=lambda p: (p.total or inf, *p.order))
            saved = cost - (other.total or cost)
            if other.flight and (saved >= MIN_SAVING or saved >= MIN_SHARE * cost > 0):
                day = other.flight.day
                on = f"{date.fromisoformat(day):%A} {say(day)}"
                out.append(f"Leave on {on} and save {rupees(saved)}.")
    if h and h.rating is not None:
        step = h.rating + MIN_RATING_STEP - 1e-9
        better = [p for p in fit if p.flight is f and p.hotel and (p.hotel.rating or 0) >= step]
        if better:
            other = min(better, key=lambda p: p.order)
            more = (other.total or 0) - cost
            if other.hotel and more > 0:
                rated = f"{name(other.hotel)}, rated {other.hotel.rating:g}"
                out.append(f"{rated}, costs {rupees(more)} more.")
    return out[:TRADES]


def _ways(trip: Trip, found: list[Pair]) -> list[str]:
    """For each limit: the cheapest plan that breaks only this one."""
    ways: dict[str, Pair] = {}
    for p in sorted(found, key=lambda p: (p.total or inf, *p.order)):
        if len(p.broken) == 1 and p.total is not None:
            ways.setdefault(p.broken[0], p)
    out = []
    for wish, p in sorted(ways.items(), key=lambda w: not w[1].over):  # the budget first
        cost = rupees(p.total or 0)
        out.append(f"A total of {cost}." if p.over else f"Without “{wish}”: {cost} in total.")
    return out


def fewer_nights(trip: Trip, flights: list[Offer], hotels: list[Offer], nights: int) -> str:
    """The same hotels for fewer nights: "" when that does not fit. Their price for the other
    nights was not searched, so the total is not exact."""
    if not trip.nights:
        return ""
    short = trip.model_copy(
        update={"nights": trip.nights.model_copy(update={"value": nights})}
    )  # fmt: skip
    stays = [h.model_copy(update={"nights": nights}) for h in hotels]
    fit = [p for p in pairs(short, flights, stays) if not p.broken and p.total is not None]
    if not fit:
        return ""
    cost = min(p.total or 0 for p in fit)
    s = "s" if nights > 1 else ""
    return f"{nights} night{s} instead of {trip.nights.value}: about {rupees(cost)} in total."

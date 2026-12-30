"""Flights that the user booked on any site: until when they can cancel for free, what the flight
costs now, and a calendar file with reminders (ADR-035).

The rule of the 48 hours is of DGCA, the aviation authority of India: Civil Aviation Requirements,
Section 3, Series M, Part II (24 February 2026, in force since 26 March 2026), paragraph 3 (e). Its
text does not say clearly that a ticket of a travel site or an agent has it too, so only a ticket
from the airline itself gets the promise. Wrong advice here costs the user money.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from agent.dates import INDIA, say_date
from agent.db import Database
from agent.travel import Offer, Travel
from agent.verify import rupees

SCHEMA = """
CREATE TABLE IF NOT EXISTS bookings (
  id TEXT PRIMARY KEY, "user" TEXT NOT NULL, last_day TEXT NOT NULL, booking TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS bookings_user ON bookings("user");
"""
FREE = timedelta(hours=48)
FREE_DAYS = 7  # from the day of the booking to the flight, inside India
REMIND = timedelta(hours=6)  # before the free time ends
DAY = timedelta(days=1)

Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=40, pattern=r"^[\w .&'-]+$"),
]
Clock = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]


class Booking(BaseModel):
    """What is kept of a ticket. No name, and no PNR: with both, a stranger can change the booking
    at the airline."""

    origin: Name
    destination: Name
    day: date
    time: Clock  # when it leaves
    back: date | None = None  # the day of the flight back
    airline: Name
    flight: Annotated[str, StringConstraints(pattern=r"^[A-Z0-9]{2} ?\d{1,4}$")] | None = None
    price: int = Field(ge=1, le=10_000_000)  # all travellers, both ways
    people: int = Field(ge=1, le=9)
    booked_on: date
    booked_at: Clock | None = None
    direct: bool  # bought from the airline itself

    @property
    def last_day(self) -> date:
        return self.back or self.day

    @property
    def leaves(self) -> datetime:
        return datetime.combine(self.day, time.fromisoformat(self.time), INDIA)

    @property
    def free_until(self) -> datetime:
        """With no time of the booking, the start of that day: never later than the real end."""
        at = time.fromisoformat(self.booked_at or "00:00")
        return datetime.combine(self.booked_on, at, INDIA) + FREE


class Guard(BaseModel):
    """free: the airline takes no charge now. ask: the rule may not cover this ticket. over, no: it
    does not cover it now, or never did. left: the flight has left."""

    state: Literal["free", "ask", "over", "no", "left"]
    text: str


class PriceNow(BaseModel):
    text: str
    offer: Offer | None = None  # a flight that costs less than the ticket
    steps: list[str] = Field(default_factory=list)  # how to change to it


def _moment(at: datetime) -> str:
    return f"{say_date(at)} at {at:%H:%M}"


CHARGE = (
    "If you cancel, the airline takes its charge. "
    "It must still return the taxes and the airport fees."
)


def guard(b: Booking, now: datetime) -> Guard:
    if b.leaves <= now:
        return Guard(state="left", text="This flight has left.")
    if (b.day - b.booked_on).days < FREE_DAYS:
        why = "This ticket has no free 48 hours: you booked it less than 7 days before the flight."
        return Guard(state="no", text=f"{why} {CHARGE}")
    end = _moment(b.free_until)
    if b.free_until <= now:
        return Guard(state="over", text=f"The free 48 hours ended on {end}. {CHARGE}")
    if not b.booked_at:
        end += ". You gave no time of the booking, so this counts from the start of that day"
    if not b.direct:
        text = (
            f"The free 48 hours of the DGCA rule end on {end}. But do not count on them: the rule "
            "may not cover a ticket from a travel site or an agent. Ask them before you cancel."
        )
        return Guard(state="ask", text=text)
    text = (
        f"You can cancel or change this ticket for free until {end}. This is a rule of DGCA. For "
        "another flight you pay the difference in price. If the airline shows a charge, do not "
        "confirm: ask it first."
    )
    return Guard(state="free", text=text)


# --- The price now --------------------------------------------------------------------------------


def _airline(o: Offer) -> str:
    return o.airlines[0] if o.airlines else ""


def _short(airline: str) -> str:
    """One source can write a longer name than the other."""
    return airline.lower().removesuffix(" airlines")


def compare(b: Booking, offers: list[Offer]) -> PriceNow:
    """The same flight, and the cheapest one of the day, next to what the user paid. Of a return
    ticket only the flight out: no source gives the flight back that the user has."""
    live = offers[0].source == "Google Flights"
    unit = f" for {b.people} people" if b.people > 1 else ""
    unit += ", both ways" if b.back else ""
    flight = "Your flight" + (" out, with a flight back that can be another one," if b.back else "")

    def cost(o: Offer) -> int:
        return o.price or 0  # a flight always has a price: only a hotel can have none

    def mine(o: Offer) -> bool:
        return o.time == b.time and _short(_airline(o)) == _short(b.airline)

    best = min(offers, key=cost)
    same = min(filter(mine, offers), key=cost, default=None)
    if same:
        if same.stops:  # the source shows only when the first plane leaves
            flight = (
                f"A trip with a change of planes at {b.time}, which can be another one than yours,"
            )
        less = b.price - cost(same)
        change = f"{rupees(abs(less))} {'less' if less > 0 else 'more'}" if less else "the same"
        price = f"{rupees(cost(same))}"
        when = f"costs {price} now" if live else f"cost {price} in a recent search"
        text = f"{flight} {when}{unit}. You paid {rupees(b.price)}: {change}."
    else:
        text = f"{offers[0].source} does not show your flight."
    if cost(best) < min(b.price, cost(same) if same else b.price):
        text += f" The lowest price of that day is {rupees(cost(best))}{unit}: "
        text += f"{_airline(best)} at {best.time}."
    offer = next((o for o in (same, best) if o and cost(o) < b.price), None)
    if not offer:
        return PriceNow(text=text if same else f"{text} No flight of that day costs less.")
    if offer.open:
        text += f" Not checked: {', '.join(offer.open)}."
    steps = [
        "Open the new ticket up to the last page before you pay. Is it still less, with its fees "
        "and with the same class and bags as your ticket?",
        "Open your ticket where you bought it, and start to cancel it. Look for the refund. Do not "
        "confirm yet. If it shows no refund, ask first.",
        f"Change only if the refund is more than the new price, {rupees(cost(offer))} here. "
        "Then buy the new ticket first, and cancel the old one right after that. Until the refund "
        "comes, you have paid for both.",
    ]
    return PriceNow(text=text, offer=offer, steps=steps)


async def price_now(travel: Travel, b: Booking, live: bool) -> PriceNow:
    """`live`: ask Google Flights, for 15 credits. Else only the free prices, up to 48 hours old."""
    asked = {
        "origin_city": b.origin,
        "destination_city": b.destination,
        "departure_date": b.day.isoformat(),
        "passengers": str(b.people),
    }
    kind = "SearchOnewayFlight"
    if b.back:
        kind, asked["return_date"] = "SearchRoundtripFlights", b.back.isoformat()
    found = await travel.search(kind, asked, free=not live, live=live)
    if found.offers:
        return compare(b, found.offers)
    nothing = "There is no recent price for that day. A live check can find one."
    return PriceNow(text=found.note if live else nothing)


# --- The calendar file: RFC 5545 -----------------------------------------------------------------


def _text(value: str) -> str:
    for sign in "\\;,":
        value = value.replace(sign, f"\\{sign}")
    return value.replace("\n", "\\n")


def _fold(line: str) -> str:
    """At most 75 bytes in a line."""
    out, size = "", 0
    for c in line:
        size += len(c.encode())
        if size > 75:
            out, size = f"{out}\r\n ", 1 + len(c.encode())
        out += c
    return out


def calendar(bid: str, b: Booking, now: datetime) -> str:
    """The end of the free 48 hours, the check-in and the flight, each as an event of its own: some
    calendars ignore a second alarm of an event."""
    route = f"{b.origin} to {b.destination}"
    look = "The airline can change the time: look at its site."
    rule, late = guard(b, now), b.free_until - REMIND
    name = " ".join(filter(None, (b.airline, b.flight)))
    events = [("flight", b.leaves, f"{name}: {route}", look)]
    if b.leaves - DAY > now:
        events.insert(0, ("check-in", b.leaves - DAY, f"Check in online: {route}", look))
    if rule.state in ("free", "ask") and late > now:
        last = "Last hours to cancel for free" if rule.state == "free" else "The 48 hours end soon"
        events.insert(0, ("cancel", late, f"{last}: {route}", rule.text))
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//BookingDesk//EN"]
    for kind, at, title, words in events:
        lines += [
            "BEGIN:VEVENT",
            f"UID:{bid}-{kind}@bookingdesk",
            f"DTSTAMP:{now.astimezone(UTC):%Y%m%dT%H%M%SZ}",
            f"DTSTART:{at.astimezone(UTC):%Y%m%dT%H%M%SZ}",
            f"SUMMARY:{_text(title)}",
            f"DESCRIPTION:{_text(words)}",
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{_text(title)}",
            "TRIGGER:PT0M",
            "END:VALARM",
            "END:VEVENT",
        ]
    return "".join(f"{_fold(line)}\r\n" for line in [*lines, "END:VCALENDAR"])


# --- The table -----------------------------------------------------------------------------------


async def save(db: Database, bid: str, user: str, b: Booking) -> None:
    await db.execute(
        'INSERT INTO bookings (id, "user", last_day, booking) VALUES (?, ?, ?, ?)',
        (bid, user, b.last_day.isoformat(), b.model_dump_json()),
    )


async def all_of(db: Database, user: str) -> dict[str, Booking]:
    """Of this user, by the day of the flight."""
    rows = await db.execute('SELECT id, booking FROM bookings WHERE "user" = ?', (user,))
    found = {bid: Booking.model_validate_json(text) for bid, text in rows}
    return dict(sorted(found.items(), key=lambda item: item[1].leaves))


async def forget_old(db: Database, oldest: date) -> None:
    await db.execute("DELETE FROM bookings WHERE last_day < ?", (oldest.isoformat(),))

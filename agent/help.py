"""Questions about the app and not about a trip: "can I talk to a person?". Code has the answers, so
none of them promises something that the app does not do."""

from __future__ import annotations

import re

from agent.words import closes, orders

PERSON = "This prototype has no support team, so no person can answer here."
WRITE = "No person can answer here. Write to {contact}."
BOOKING = (
    "BookingDesk takes no bookings and no payments, so it has no booking of yours. "
    "The site that sold it can change, cancel or refund it."
)
BOOK = "BookingDesk takes no bookings. The key “Open on” in a plan opens the site that sells it."
RULES = (
    "No source tells me the rules for a refund or a change. Read them on the site that sells it."
)
DATA = (
    "I keep a trip for up to {days} days after its last message, and Delete removes it at once. "
    "The page Privacy says the rest: its link is on the first screen."
)
HOW = (
    "Say where, when and your limits, like: Delhi to Goa in January for 3 nights, 2 people, "
    "flight and hotel under 45,000. I compare the days and check each limit. "
    "You book on the site that sells it."
)
WELCOME = "You are welcome."

_MINE = r"(?:bookings?|tickets?|reservations?|orders?|payments?|money|pnr)"
ANSWERS = (
    (
        r"\b(?:talk|speak|chat|connect)\b[^.?!]* (?:to|with) (?:an? |some |the |your )*"
        r"(?:real |live |human )?(?:person|human|agent|someone|somebody|representative|staff|team)"
        r"|\bcustomer (?:care|service|support)\b"
        r"|\b(?:support|contact) (?:team|number|email|details)\b"
        r"|\bhelp ?line\b|\bcomplain|\bcontact you\b|\bphone number\b",
        PERSON,
    ),
    (
        r"\bprivacy\b|\b(?:my|our|personal) (?:data|information|details)\b|\bdelete my account\b",
        DATA,
    ),
    (r"\b(?:non-?)?refundable\b|\b(?:cancellation|baggage) (?:polic|rule|charge|fee)", RULES),
    (
        rf"\b(?:cancel|change|reschedule|track|status|where)\b[^.?!]*\b{_MINE}\b"
        r"|\brefunds?\b|\bpnr\b|\binvoice\b",
        BOOKING,
    ),
    (
        r"^\W*(?:please )?(?:help|hello|hi|hey|namaste|start)(?: me| there)?\W*$"
        r"|\bhow (?:does|do) (?:this|it|you|bookingdesk) work\b|\bwhat (?:can|do) you do\b"
        r"|\bwho are you\b|\bwhat is (?:this|bookingdesk)\b|\bhow (?:do|can) i use\b",
        HOW,
    ),
)


def about_app(message: str, keep_days: int, contact: str = "") -> str | None:
    """The answer to a question about the app, or None. The caller asks only for a message that
    changes nothing in the trip."""
    said = message.lower().replace("\u2019", "'")
    for pattern, answer in ANSWERS:
        if re.search(pattern, said):
            answer = WRITE if contact and answer is PERSON else answer
            return answer.format(days=keep_days, contact=contact)
    if closes("", message):
        return WELCOME
    return BOOK if orders(message) else None

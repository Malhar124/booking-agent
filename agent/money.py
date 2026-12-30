"""Amounts of money in the words of a user, and in the answers. One app works in one currency:
it searches, compares and shows prices in it, and it converts nothing."""

from __future__ import annotations

import re
from typing import Literal

Currency = Literal["INR", "USD"]
SYMBOLS: dict[Currency, str] = {"INR": "₹", "USD": "$"}
# What a user writes before and after a number. The last row is for currencies of no app.
MARKS: dict[Currency | None, tuple[str, str]] = {
    "INR": (r"₹|\binr", r"₹|rupees?\b|rs\b|inr\b|/-"),
    "USD": (r"\$|\busd", r"\$|dollars?\b|usd\b|bucks\b"),
    None: (r"[€£]|\beur|\bgbp", r"[€£]|euros?\b|eur\b|pounds?\b|gbp\b"),
}
# Not in the middle of a number: with a try at each digit, 2,000 digits took seconds.
DIGITS = r"(?<!\d)(?<!\d,)\d+(?:,\d+)*"
AMOUNT = (
    rf"(?P<before>{'|'.join(b for b, _ in MARKS.values())})?\s*(?P<n>{DIGITS})(?:\.\d+)?"
    rf"\s*(?P<after>{'|'.join(a for _, a in MARKS.values())})?"
)
UNITS = {"k": 1_000, "t": 1_000, "l": 100_000}


def money(n: float, currency: Currency) -> str:
    text = f"{round(n):,}"
    if currency == "INR":  # 1,20,000: groups of two before the last three digits
        text = re.sub(r"(?<=\d)(?=(?:\d\d)+\d{3}$)", ",", str(round(n)))
        text = re.sub(r"(?<=\d)(?=\d{3}$)", ",", text)
    return SYMBOLS[currency] + text


def digits(said: str) -> str:
    """Lower-case text with each amount in digits: "rs. 1.5 lakh" is "₹150000"."""
    said = re.sub(r"\brs\b\.?\s*(?=\d)", "₹", said)
    return re.sub(
        rf"({DIGITS}(?:\.\d+)?)\s*(k|thousand|lakhs?|lacs?)\b",
        lambda m: str(round(float(m[1].replace(",", "")) * UNITS[m[2][0]])),
        said,
    )


RUPEES = (  # each way to write an amount
    rf"(?:(?:₹|\brs\b\.?|\binr\b)\s*)?{DIGITS}(?:\.\d+)?"
    rf"(?:\s*(?:k|thousand|lakhs?|lacs?)\b)?(?:\s*(?:{MARKS['INR'][1]}))?"
)


def without(said: str, amounts: set[int]) -> str:
    """A text without these amounts: 10000 is also "10k", "rs 10,000" and "0.1 lakh"."""

    def left(m: re.Match[str]) -> str:
        amount = re.search(AMOUNT, digits(m[0].lower()))
        return ";" if amount and number(amount) in amounts else m[0]

    return re.sub(RUPEES, left, said, flags=re.I)


def number(m: re.Match[str]) -> int:
    """The number of an AMOUNT."""
    return int(m["n"].replace(",", ""))


def is_in(m: re.Match[str], currency: Currency) -> bool:
    """Whether an AMOUNT with a mark is in this currency."""
    before, after = MARKS[currency]
    return bool(re.fullmatch(before, m["before"] or "") or re.fullmatch(after, m["after"] or ""))


def words(m: re.Match[str]) -> str:
    """An AMOUNT as the user wrote it: "$40", "900 euros"."""
    return f"{m['before'] or ''}{m['n']} {m['after'] or ''}".strip()

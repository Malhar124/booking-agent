"""BookingDesk: one turn of the booking agent.

SchemaGate's local model reads every value from the user's words (first the topic, then the
fields). Gemma only picks the next step: a tool name or a short reply. Code builds the tool
arguments from the state and validates them. A restaurant (SGD sample data) is booked only after
an explicit confirm; a flight or a hotel is handed to the site that sells it (agent/travel.py).
"""

from __future__ import annotations

import re
import secrets
from collections.abc import AsyncIterator
from typing import Any, Protocol

import httpx
import jsonschema
from pydantic import BaseModel, Field

from agent import sgd
from agent.dates import CLOCK, clock_times, month_days
from agent.llm import LLMError, Reply, Tool
from agent.travel import LIVE, NEEDS, Found
from gateway.middleware import forward

Json = dict[str, Any]
Event = dict[str, Any]

HISTORY = 6  # earlier messages Gemma sees (even, so they start with a user message)
SHOWN = 3  # search results per answer
LISTING = "I found these options:"  # the first line of an answer that lists results
CONFIRM = "Please confirm."  # the start of an answer that shows a booking to confirm
# search intent -> (booking intent, fields shown for each result; the first one names it)
SEARCHES = {
    "FindRestaurants": (
        "ReserveRestaurant",
        ["restaurant_name", "cuisine", "price_range", "street_address"],
    ),
    "SearchHotel": (
        "ReserveHotel",
        ["hotel_name", "star_rating", "price_per_night", "rating", "street_address"],
    ),
    "SearchOnewayFlight": (
        "ReserveOnewayFlight",
        [
            "airlines",
            "origin_airport",
            "destination_airport",
            "outbound_departure_time",
            "number_stops",
            "price",
        ],
    ),
    "SearchRoundtripFlights": (
        "ReserveRoundtripFlights",
        [
            "airlines",
            "origin_airport",
            "destination_airport",
            "outbound_departure_time",
            "number_stops",
            "inbound_departure_time",
            "return_stops",
            "return_flight",
            "price",
        ],
    ),
}
HANDOFF = {SEARCHES[s][0] for s in LIVE}  # bookings that the site of the option makes
# Fields the user asks for, not properties of an option: the mock search does not filter on them.
ASKED = ("date", "time", "passengers", "party_size", "number_of")
SYSTEM = """You are BookingDesk. You find restaurants, hotels and flights.
Each user message ends with the booking state. An extractor fills in the known values.
If the user wants a search or a booking and its required fields are known, call that tool.
A booking tool only shows a confirmation or a link to the site that sells it.
Never say that a booking is done.
Otherwise reply in at most two short sentences: ask for missing fields, or answer the user.
Never invent names, prices or times that are not in the state."""


class State(BaseModel):
    domain: sgd.Domain | None = None
    intents: dict[str, str] = Field(default_factory=dict)  # domain -> active intent
    slots: dict[str, dict[str, str]] = Field(default_factory=dict)  # domain -> slot -> value
    results: list[dict[str, str]] = Field(default_factory=list)
    searched: str | None = None  # the search intent that produced the results
    pending: Json | None = None  # the booking that waits for the user's confirm
    bookings: list[Json] = Field(default_factory=list)
    history: list[tuple[str, str]] = Field(default_factory=list)  # (user | model, text)


class GateError(Exception):
    """`busy`: nobody read the message, because the model is down, loading or overloaded."""

    def __init__(self, message: str, busy: bool = False) -> None:
        super().__init__(message)
        self.busy = busy


class JsonSource(Protocol):
    async def ready(self) -> bool: ...

    async def json(self, prompt: str, schema: Json, max_tokens: int) -> tuple[Any, Json]: ...


class Planner(Protocol):
    async def chat(
        self, system: str, messages: list[tuple[str, str]], tools: list[Tool]
    ) -> Reply: ...


class Search(Protocol):
    async def search(self, intent: str, args: dict[str, str]) -> Found: ...


class Gate:
    """SchemaGate with the cloud path off: cache, then the local model with the grammar mask."""

    def __init__(
        self, base: str, transport: httpx.AsyncBaseTransport | None = None, timeout_s: float = 180
    ) -> None:
        self.base, self.transport, self.timeout_s = base, transport, timeout_s

    async def ready(self) -> bool:
        """Whether the local model can answer now."""
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=3) as http:
                health = (await http.get(f"{self.base}/healthz", headers=forward())).json()
        except (httpx.HTTPError, ValueError):
            return False
        return isinstance(health, dict) and health.get("worker") == "ok"

    async def json(self, prompt: str, schema: Json, max_tokens: int) -> tuple[Any, Json]:
        options = {"max_tokens": max_tokens, "cloud": False}
        body = {"prompt": prompt, "schema": schema, "options": options}
        try:
            async with httpx.AsyncClient(transport=self.transport, timeout=self.timeout_s) as http:
                r = await http.post(f"{self.base}/v1/generate", json=body, headers=forward())
            data = r.json()
        except (httpx.TransportError, ValueError) as e:
            raise GateError(f"SchemaGate failed: {type(e).__name__}", busy=True) from e
        if r.status_code != 200 or not isinstance(data, dict) or not data.get("valid"):
            detail = data.get("detail") if isinstance(data, dict) else None
            code = detail.get("code") if isinstance(detail, dict) else "invalid_output"
            busy = r.status_code in (429, 503)
            raise GateError(f"SchemaGate {r.status_code}: {code}", busy)
        meta = {k: data.get(k) for k in ("path", "latency_ms", "fallback_reason")}
        return data["output"], meta


def route_prompt(current: str | None, context: str, message: str) -> str:
    return (
        f"Current topic: {current or 'none'}\nAgent: {context or '(start)'}\nUser: {message}\n"
        "Which booking is the user's message about? Short answers keep the current topic."
    )


def extract_prompt(context: str, message: str) -> str:
    return (
        f"Agent: {context or '(start)'}\nUser: {message}\n"
        "Fill only the fields that the user states or accepts in this message. "
        "Copy each value exactly as written."
    )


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


def search(pool: list[dict[str, str]], args: dict[str, str]) -> list[dict[str, str]]:
    # shortcut: values are not normalized ("March 5th" vs "2019-03-05"), so dates, times and
    # counts do not filter; every option shows the user's own values. Upgrade: a date parser.
    asked = {k: v for k, v in args.items() if any(a in k for a in ASKED)}
    want = {k: v.lower() for k, v in args.items() if k not in asked and v != sgd.DONTCARE}
    hits = [e for e in pool if all(e[k].lower() == v for k, v in want.items() if k in e)]
    return [e | {k: v for k, v in asked.items() if k in e} for e in hits[:SHOWN]]


class Agent:
    def __init__(
        self, ds: sgd.Dataset, gate: JsonSource, llm: Planner | None, travel: Search | None = None
    ) -> None:
        """With no `travel`, flights and hotels also use SGD's sample data (the benches)."""
        self.gate, self.llm, self.travel = gate, llm, travel
        self.services = {d: ds.services[s] for d, s in sgd.SERVICES.items() if s in ds.services}
        self.schemas = {d: sgd.extraction_schema(s) for d, s in self.services.items()}
        self.pool = sgd.results_pool(ds)

    def _intent(self, domain: sgd.Domain, name: str) -> Json:
        return next(i for i in self.services[domain]["intents"] if i["name"] == name)

    async def turn(self, state: State, message: str) -> AsyncIterator[Event]:
        context = state.history[-1][1] if state.history else ""
        state.history.append(("user", message))
        waited, state.pending = state.pending, None  # a new message replaces an open booking
        if closes(context, message):
            yield {
                "type": "step",
                "step": "plan",
                "tool": None,
                "by": "rules",
                "error": "not needed",
            }
            booked = "Nothing was booked. " if waited else ""
            yield self._say(state, f"{booked}Is there anything else I can help you with?")
            return
        before = state.model_dump(include={"domain", "intents", "slots"})
        try:
            out, meta = await self.gate.json(
                route_prompt(state.domain, context, message), sgd.domain_schema(), 32
            )
            if out["domain"] in self.services and out["domain"] != state.domain:
                state.domain, state.results, state.searched = out["domain"], [], None
            yield {"type": "step", "step": "route", "domain": out["domain"], **meta}
            if state.domain:
                out, meta = await self.gate.json(
                    extract_prompt(context, message), self.schemas[state.domain], 160
                )
                values = sgd.read_extraction(out, self.services[state.domain])
                service = self.services[state.domain]
                intent = next_intent(service, state.intents.get(state.domain), context, message)
                heard = context  # the agent's words that can give a value
                if self.travel and state.searched in LIVE:
                    # Code takes the values of the option that is named, so only a question counts:
                    # the extractor also read the city "EWR" in the list of flights.
                    heard = " ".join(re.findall(r"[^.?!\n]*\?", context))
                elif context.startswith(LISTING) and intent in SEARCHES:
                    # The extractor also copies names from the list. A booking may take them
                    # ("book the first one"), a search may not.
                    heard = ""
                kept, dropped = ground(service, values, f"{heard}\n{message}")
                self._merge(state, kept)
                state.intents[state.domain] = intent
                option = self._take_named_option(state, message, kept)
                yield {
                    "type": "step",
                    "step": "extract",
                    "values": kept,
                    "dropped": dropped,
                    **({"option": option} if option else {}),
                    **meta,
                }
        except GateError as e:
            state.pending = waited  # the message was not read, so it replaces nothing
            yield {"type": "step", "step": "error", "error": str(e)}
            text = "I could not read that message. Please try again."
            if e.busy:
                text = "The language model is not ready. Please send the message again in a minute."
            yield self._say(state, text)
            return
        changed = before != state.model_dump(include={"domain", "intents", "slots"})

        tool, text, trace = await self._plan(state, changed)
        yield {"type": "step", "step": "plan", "tool": tool, **trace}
        link = None
        if tool:
            text, trace = await self._act(state, tool)
            link = trace.get("link")
            yield {"type": "step", "step": "tool", "intent": tool, **trace}
        yield self._say(state, text, link)

    def _take_named_option(self, state: State, message: str, said: Json) -> str | None:
        """A typed booking that names a shown option takes its values, as the Choose button
        does; values the user just gave win. Returns the option's name."""
        assert state.domain
        if not state.searched or state.intents[state.domain] != SEARCHES[state.searched][0]:
            return None
        option = named_option(state.results, state.searched, message)
        if option is None:
            return None
        names = {s["name"] for s in self.services[state.domain]["slots"]}
        state.slots.setdefault(state.domain, {}).update(
            {k: v for k, v in option.items() if k in names and k not in said}
        )
        return option[SEARCHES[state.searched][1][0]]

    def _merge(self, state: State, values: Json) -> None:
        assert state.domain
        slots = state.slots.setdefault(state.domain, {})
        for k, v in values.items():
            if isinstance(v, str) and v.strip():
                slots[k] = v.strip()

    async def _plan(self, state: State, changed: bool) -> tuple[str | None, str, Json]:
        """Gemma picks the step; the rules pick it when Gemma cannot answer."""
        error = "no planner"
        if self.llm:
            try:
                tools = self._tools(state)
                reply = await self.llm.chat(SYSTEM, self._messages(state), tools)
                if reply.tool and reply.tool not in {t.name for t in tools}:
                    raise LLMError("bad_response", f"tool {reply.tool!r} was not offered")
                return reply.tool, reply.text, {"by": "gemma", "tokens": reply.tokens}
            except LLMError as e:
                error = e.reason
        tool, text = self.rules(state, changed)
        return tool, text, {"by": "rules", "error": error}

    def rules(self, state: State, changed: bool) -> tuple[str | None, str]:
        if state.domain is None:
            return None, "I can book a restaurant, a hotel or a flight. What would you like?"
        if not changed:
            return None, "Is there anything else I can help you with?"
        intents = self.services[state.domain]["intents"]
        first_search = next(i["name"] for i in intents if not i["is_transactional"])
        return state.intents.get(state.domain, first_search), ""

    def _messages(self, state: State) -> list[tuple[str, str]]:
        *earlier, (_, message) = state.history
        return [*earlier[-HISTORY:], ("user", f"{message}\n\n[state]\n{self._summary(state)}")]

    def _summary(self, state: State) -> str:
        if state.domain is None:
            return "Topic: none yet."
        intent = state.intents.get(state.domain)
        known = state.slots.get(state.domain, {})
        lines = [
            f"Topic: {state.domain}. Active intent: {intent or 'none'}.",
            "Known: " + ("; ".join(f"{k}={v}" for k, v in known.items()) or "nothing"),
        ]
        if intent:
            missing = [s for s in self._required(state.domain, intent) if s not in known]
            lines.append(f"Missing for {intent}: {', '.join(missing) or 'none'}.")
        return "\n".join(lines)

    def _tools(self, state: State) -> list[Tool]:
        if state.domain is None:
            return []
        return [
            Tool(
                i["name"],
                f"{i['description']}. Needs: {', '.join(self._required(state.domain, i['name']))}."
                + (
                    " Gives the user a link to book it on the site that sells it."
                    if self.travel and i["name"] in HANDOFF
                    else " Shows the user a confirmation."
                    if i["is_transactional"]
                    else ""
                ),
            )
            for i in self.services[state.domain]["intents"]
        ]

    def _required(self, domain: sgd.Domain, name: str) -> list[str]:
        extra = NEEDS.get(name, []) if self.travel else []
        return [*self._intent(domain, name)["required_slots"], *extra]

    async def _act(self, state: State, name: str) -> tuple[str, Json]:
        """Run one tool with arguments from the state: ask, search, propose a booking, or hand a
        flight or a hotel to the site that sells it."""
        assert state.domain
        service, intent = self.services[state.domain], self._intent(state.domain, name)
        state.intents[state.domain] = name
        if self.travel and name in HANDOFF:
            return self._handoff(state)
        known = state.slots.get(state.domain, {})
        categorical = {s["name"] for s in service["slots"] if s["is_categorical"]}
        defaults = {
            k: v
            for k, v in intent["optional_slots"].items()
            if k in categorical and v != sgd.DONTCARE
        }
        names = [*intent["required_slots"], *intent["optional_slots"]]
        if self.travel and name in LIVE:
            # A chosen live option can have a value that SGD does not list (the airline
            # "Frontier"). It does not filter the next search.
            listed = {s["name"]: [*s["possible_values"], sgd.DONTCARE] for s in service["slots"]}
            known = {k: v for k, v in known.items() if k not in categorical or v in listed[k]}
        args = defaults | {k: known[k] for k in names if k in known}
        missing = [k for k in self._required(state.domain, name) if k not in known]
        if missing:
            slot = next(s for s in service["slots"] if s["name"] == missing[0])
            desc = slot["description"]
            return f"Please tell me the {desc[0].lower()}{desc[1:]}.", {"missing": missing}
        try:
            jsonschema.validate(args, sgd.tool_schema(service, intent))
        except jsonschema.ValidationError as e:  # extraction is schema-bound; this is a guard
            return "Some details do not fit this booking. Please check them.", {"error": e.message}
        if intent["is_transactional"]:
            state.pending = {"domain": state.domain, "intent": name, "args": args}
            fields = "; ".join(f"{k.replace('_', ' ')}: {v}" for k, v in args.items())
            return f"{CONFIRM} {intent['description']}: {fields}.", {"args": args}
        if self.travel and name in LIVE:
            found = await self.travel.search(
                name, args | {k: known[k] for k in NEEDS.get(name, [])}
            )
            state.results, state.searched = found.options, name
            trace: Json = {"args": args, "found": len(found.options)}
            if found.link:
                trace["link"] = {"site": found.site, "url": found.link}
            if not found.options:
                more = f" Search it on {found.site}." if found.link else ""
                return found.note + more, trace | {"note": found.note}
            return _listing(name, state.results, "Open one on its site to book it."), trace
        state.results, state.searched = search(self.pool.get(name, []), args), name
        if not state.results:
            return "I found no match. Try another place or fewer filters.", {
                "args": args,
                "found": 0,
            }
        text = _listing(name, state.results, "Choose one to book it.")
        return text, {"args": args, "found": len(state.results)}

    def _handoff(self, state: State) -> tuple[str, Json]:
        """The site of the option books it: give the link of the one option the slots name."""
        assert state.domain
        known = state.slots.get(state.domain, {})
        names = {s["name"] for s in self.services[state.domain]["slots"]}
        fits = [
            r for r in state.results if all(known.get(k) == v for k, v in r.items() if k in names)
        ]
        if state.searched:
            state.intents[state.domain] = state.searched  # the options stay on screen
        if len(fits) != 1 or state.searched is None:
            first = "Open" if state.results else "Search first, then open"
            return f"{first} the option you want on its site to book it.", {"handoff": None}
        option, key = fits[0], SEARCHES[state.searched][1][0]
        link = {"site": option["site"], "url": option["link"]}
        text = f"Open {option[key]} on {option['site']} to book it."
        return text, {"handoff": option[key], "link": link}

    async def select(self, state: State, index: int) -> list[Event]:
        """The user picks a shown option: its values fill the slots, then the booking step runs."""
        if state.domain is None or state.searched is None or not 0 <= index < len(state.results):
            raise IndexError("no such option")
        names = {s["name"] for s in self.services[state.domain]["slots"]}
        option = state.results[index]
        state.slots.setdefault(state.domain, {}).update(
            {k: v for k, v in option.items() if k in names}
        )
        state.history.append(("user", f"[chose option {index + 1}]"))
        booking = SEARCHES[state.searched][0]
        text, trace = await self._act(state, booking)
        return [
            {"type": "step", "step": "tool", "intent": booking, **trace},
            self._say(state, text, trace.get("link")),
        ]

    def confirm(self, state: State, accept: bool) -> list[Event]:
        pending, state.pending = state.pending, None
        state.history.append(("user", "[confirmed]" if accept else "[cancelled]"))
        if pending is None:
            return [self._say(state, "There is no booking to confirm.")]
        if not accept:
            return [self._say(state, "Cancelled. Nothing was booked.")]
        booking = pending | {"confirmation": "BD-" + secrets.token_hex(3).upper()}
        state.bookings.append(booking)
        state.intents.pop(pending["domain"], None)
        text = f"Booked. Your confirmation number is {booking['confirmation']}."
        return [{"type": "step", "step": "book", **booking}, self._say(state, text)]

    def _say(self, state: State, text: str, link: Json | None = None) -> Event:
        """The reply; `link` is a search or an option on the site that books it."""
        state.history.append(("model", text))
        event = {"type": "reply", "text": text, "state": state.model_dump(exclude={"history"})}
        return event | ({"link": link} if link else {})


def _listing(name: str, results: list[dict[str, str]], then: str) -> str:
    show = SEARCHES[name][1]
    lines = [
        f"{n}. {e[show[0]]}: "
        + ", ".join(f"{k.replace('_', ' ')} {e[k]}" for k in show[1:] if k in e)
        for n, e in enumerate(results, 1)
    ]
    return f"{LISTING}\n" + "\n".join(lines) + f"\n{then}"

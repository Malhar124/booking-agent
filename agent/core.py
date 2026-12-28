"""BookingDesk: one turn of the booking agent.

SchemaGate's local model reads every value from the user's words (first the topic, then the
fields). Gemma only picks the next step: a tool name or a short reply. Code builds the tool
arguments from the state and validates them. A restaurant (SGD sample data) is booked only after
an explicit confirm; a flight or a hotel is handed to the site that sells it (agent/travel.py).
"""

from __future__ import annotations

import re
import secrets
from collections.abc import AsyncIterator, Collection
from typing import Any, Protocol

import httpx
import jsonschema
from pydantic import BaseModel, Field

from agent import sgd
from agent.cities import said_cities
from agent.dates import to_count
from agent.llm import LLMError, Reply
from agent.money import Currency
from agent.plan import DAY, FILTERS, PAID_STEPS, STEPS, Try, amount, borrow, tries, wishes
from agent.sgd import SEARCHES
from agent.travel import (
    BEFORE_TAXES,
    LIVE,
    NEEDS,
    WHICH_CITY,
    WISHES,
    Check,
    Found,
    checks,
    name_wish,
    read_limit,
)
from agent.words import (
    CONFIRM,
    Denied,
    asks_cheaper,
    closes,
    denied,
    ground,
    named_option,
    next_intent,
    one_day,
    own_fields,
    says,
    split_wish,
    topic_said,
    trip_budget,
    yes_or_no,
)
from gateway.middleware import forward

Json = dict[str, Any]
Event = dict[str, Any]

HISTORY = 6  # earlier messages Gemma sees (even, so they start with a user message)
SHOWN = 3  # search results per answer
WISHES_KEPT = 5  # free wishes of one topic, the newest ones
LISTING = "I found these options:"  # the first line of an answer that lists results
WAITS = f"Your booking still waits. {CONFIRM}"
NOT_MADE = "The booking that waited was not made."
RANGE = "price_range"
# The field of the only day in a message: right in 132 of 132 SGD turns. A flight has none here:
# in 219 of 563 turns it was another day, often the way back.
DAY_FIELD = {"hotel": "check_in_date", "restaurant": "date"}
WISHED = {"domain", "intents", "slots", "avoid", "budget"}  # the parts of State that a user sets
FACTS = WISHES | {
    "number_of_days": "{} nights",
    "passengers": "{} travellers",
    "party_size": "{} guests",
}
DAYS = ("departure_date", "return_date")  # an option has them when its day is another one
HANDOFF = {SEARCHES[s][0] for s in LIVE}  # bookings that the site of the option makes
# Fields the user asks for, not properties of an option: the mock search does not filter on them.
ASKED = ("date", "time", "passengers", "party_size", "number_of")
SYSTEM = """You are BookingDesk. You find {}.
Each user message ends with the booking state.
The last message gave no new value, so there is no new search or booking now. Answer the user in at
most two short sentences. You cannot search or book, so never say that you do, did or will.
A search starts when the user gives a place, a date or another wish.
You know only what this conversation says about an option. For any other question about it (is it
good, quiet, open, near, for children), say that you do not know, and do not guess."""


class State(BaseModel):
    domain: sgd.Domain | None = None
    intents: dict[str, str] = Field(default_factory=dict)  # domain -> active intent
    slots: dict[str, dict[str, str]] = Field(default_factory=dict)  # domain -> slot -> value
    # domain -> slot -> values that the user does not want
    avoid: dict[str, dict[str, list[str]]] = Field(default_factory=dict)
    budget: int | None = None  # for the whole trip
    fare: int | None = None  # the price of the trip's flight: the opened one, or the lowest
    currency: Currency = "USD"  # of the budget, the fare, the limits and the results
    results: list[dict[str, str]] = Field(default_factory=list)
    checks: list[Check] = Field(default_factory=list)  # the wishes, for the results
    guess: dict[str, str] = Field(default_factory=dict)  # slot -> the city in "Did you mean ...?"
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


class Writer(Protocol):
    async def chat(self, system: str, messages: list[tuple[str, str]]) -> Reply: ...


class Search(Protocol):
    async def search(
        self,
        intent: str,
        args: dict[str, str],
        avoid: dict[str, list[str]],
        other_days: bool = False,
        free: bool = False,
        cheapest: bool = False,
    ) -> Found: ...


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
        # No cache: it keeps the prompt, so a deleted trip would leave its words there.
        options = {"max_tokens": max_tokens, "cloud": False, "use_cache": False}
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


def give_up_prompt(said: list[str]) -> str:
    return (
        "\n".join(f"User: {s}" for s in said) + "\nNo result fits all of these wishes. "
        "Which one wish does the user give up most easily? Keep what the user must have."
    )


def search(
    pool: list[dict[str, str]], args: dict[str, str], avoid: dict[str, list[str]] | None = None
) -> list[dict[str, str]]:
    # shortcut: values are not normalized ("March 5th" vs "2019-03-05"), so dates, times and
    # counts do not filter; every option shows the user's own values. Upgrade: a date parser.
    asked = {k: v for k, v in args.items() if any(a in k for a in ASKED)}
    want = {k: v.lower() for k, v in args.items() if k not in asked and v != sgd.DONTCARE}
    limit = read_limit(args, "max_price")
    hits = [
        e
        for e in pool
        if all(e[k].lower() == v for k, v in want.items() if k in e)
        and (limit is None or (amount(e) or 0) <= limit)
        and not any(e.get(k) in values for k, values in (avoid or {}).items())
    ]
    return [e | {k: v for k, v in asked.items() if k in e} for e in hits[:SHOWN]]


class Agent:
    def __init__(
        self,
        ds: sgd.Dataset,
        gate: JsonSource,
        llm: Writer | None,
        travel: Search | None = None,
        currency: Currency = "USD",
        topics: Collection[sgd.Domain] = tuple(sgd.SERVICES),
    ) -> None:
        """With no `travel`, flights and hotels also use SGD's sample data (the benches).
        Restaurants are always sample data, so the app leaves them out of `topics`."""
        self.gate, self.llm, self.travel, self.currency = gate, llm, travel, currency
        self.services = {
            d: sgd.with_wishes(ds.services[s])
            for d, s in sgd.SERVICES.items()
            if s in ds.services and d in topics
        }
        self.topics = [d for d in sgd.SERVICES if d in topics]
        self.left_out = set(sgd.SERVICES) - set(topics)
        self.system = SYSTEM.replace("{}", _and([f"{d}s" for d in self.topics]), 1)
        self.schemas = {d: sgd.extraction_schema(s) for d, s in self.services.items()}
        self.pool = sgd.results_pool(ds)
        self.cities = {o["city"] for o in self.pool.get("FindRestaurants", []) if "city" in o}

    def fit(self, state: State) -> State:
        """A saved conversation can be older than the settings: its amounts are in another
        currency, or its topic is gone."""
        if state.currency != self.currency:
            state.currency, state.budget, state.fare = self.currency, None, None
            state.searched, state.results, state.checks = None, [], []
            for slots in state.slots.values():
                slots.pop("max_price", None)
        if state.domain in self.left_out:
            state.domain, state.searched, state.results, state.checks = None, None, [], []
        if state.pending and state.pending["domain"] in self.left_out:
            state.pending = None
        return state

    def _names(self, domain: sgd.Domain) -> set[str]:
        """The slots that an option can fill. Its stops are no limit for the next search."""
        return {s["name"] for s in self.services[domain]["slots"]} - set(sgd.BY_CODE)

    def _intent(self, domain: sgd.Domain, name: str) -> Json:
        return next(i for i in self.services[domain]["intents"] if i["name"] == name)

    async def turn(self, state: State, message: str) -> AsyncIterator[Event]:
        context = state.history[-1][1] if state.history else ""
        if state.pending and (answer := yes_or_no(message)) is not None:
            for e in self.confirm(state, answer, message):
                yield e
            return
        state.history.append(("user", message))
        guess, state.guess = state.guess, {}
        if guess and state.domain and (answer := yes_or_no(message)) is not None:
            if not answer:
                yield self._say(state, WHICH_CITY[next(iter(guess))])
                return
            state.slots[state.domain] |= guess
            yield {
                "type": "step",
                "step": "extract",
                "values": guess,
                "dropped": {},
                "path": "rules",
            }
            async for event in self._work(state, True):
                if event["type"] == "reply":
                    event = self._say(state, event["text"], event.get("link"))
                yield event
            return
        waited, state.pending = state.pending, None  # it waits again if the message changes nothing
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
        before, searched = state.model_dump(include=WISHED), state.searched
        try:
            out, meta = {"domain": topic_said(message)}, {"path": "rules"}
            if out["domain"] not in {*self.services, *self.left_out}:
                out, meta = await self.gate.json(
                    route_prompt(state.domain, context, message), sgd.domain_schema(), 32
                )
            yield {"type": "step", "step": "route", "domain": out["domain"], **meta}
            if out["domain"] in self.left_out:
                state.pending = waited
                kinds = _and([f"{d}s" for d in self.topics])
                yield self._say(state, f"I have no {out['domain']}s. I can find {kinds}.")
                return
            if out["domain"] in self.services and out["domain"] != state.domain:
                state.domain, state.results, state.searched = out["domain"], [], None
                state.checks = []
            state.budget = trip_budget(message, self.currency) or state.budget
            if state.domain:
                out, meta = await self.gate.json(
                    extract_prompt(context, message), self.schemas[state.domain], 160
                )
                values = sgd.read_extraction(out, self.services[state.domain])
                service = self.services[state.domain]
                intent = next_intent(service, state.intents.get(state.domain), context, message)
                heard = context  # the agent's words that can give a value
                if (self.travel and searched in LIVE) or (
                    LISTING in context and intent in SEARCHES
                ):
                    # The extractor also copies names from a list ("EWR" as a city), so only a
                    # question counts. A typed booking takes them from the option that it names.
                    heard = " ".join(re.findall(r"[^.?!\n]*\?", context))
                if state.domain == "restaurant" and intent in SEARCHES:
                    # The sample data has a closed list of cities. Right in 307 of 307 SGD turns.
                    # Not for a booking: a restaurant can have another city in its name.
                    named = [c for c in self.cities if says(c, message.lower())]
                    values = ({"city": named[0]} if len(named) == 1 else {}) | values
                if (field := DAY_FIELD.get(state.domain)) and (day := one_day(message)):
                    values = {field: day} | values
                if state.domain == "flight":
                    # Only an empty field: "I want to return to Delhi" names no new destination.
                    known = set(state.slots.get("flight", {}))
                    known |= {k for k, v in values.items() if v != sgd.DONTCARE}
                    values |= {k: v for k, v in said_cities(message).items() if k not in known}
                no = denied(service, values, message, state.slots.get(state.domain))
                values = {k: v for k, v in values.items() if k not in no.cleared | no.dropped}
                kept, dropped = ground(service, values, f"{heard}\n{message}")
                kept = own_fields(service, kept, message, self.currency)
                kept |= dict.fromkeys(no.false, "False")
                had = set(state.slots.get(state.domain, {}))
                self._merge(state, kept, no)
                gone = sorted(had - set(state.slots[state.domain]))
                state.intents[state.domain] = intent
                option = self._take_named_option(state, message, kept)
                yield {
                    "type": "step",
                    "step": "extract",
                    "values": kept,
                    "dropped": dropped,
                    **({"cleared": gone} if gone else {}),
                    **({"avoid": no.avoid} if no.avoid else {}),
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
        changed = before != state.model_dump(include=WISHED)
        if not changed:
            state.pending = waited
        work = self._work(state, changed)
        if not changed and asks_cheaper(message) and any(map(_priced, state.results)):
            work = self._cheaper(state)
        async for event in work:
            if event["type"] == "reply":
                text = event["text"]
                if waited and not changed:
                    text += f"\n{WAITS}"
                elif waited and not state.pending:
                    text += f"\n{NOT_MADE}"
                event = self._say(state, text, event.get("link"))
            yield event

    async def _work(self, state: State, changed: bool) -> AsyncIterator[Event]:
        """Plan and act. A search that finds nothing is tried again with one thing changed, at
        most STEPS searches in all, and the answer says what changed. The local model picks the
        wish that goes first; code limits and runs the searches. Ends with the reply."""
        tool, text, trace = await self._plan(state, changed)
        yield {"type": "step", "step": "plan", "tool": tool, **trace}
        if not tool:
            yield self._reply(state, text)
            return
        text, trace = await self._act(state, tool)
        yield {"type": "step", "step": "tool", "intent": tool, **trace}
        first, link, args, tried = text, trace.get("link"), trace.get("args", {}), list[Try]()
        paid = self.travel and tool == "SearchHotel"
        names = wishes(tool, args) if trace.get("answered") else []
        first_out = await self._easiest(state, names) if len(names) > 1 else None
        if first_out:
            names = [first_out, *(n for n in names if n != first_out)]
        for change in tries(names)[: (PAID_STEPS if paid else STEPS) - 1]:
            by = "local model" if first_out and not tried else "rules"
            tried.append(change)
            yield _changed(tool, change.label, by)
            text, trace = await self._search(state, tool, args, change)
            yield {"type": "step", "step": "tool", "intent": tool, **trace}
            if not trace.get("answered"):  # it found options, or the source failed
                break
        if tried and state.results:
            text = f"Nothing fits all your wishes. I searched {tried[-1].label}.\n{text}"
            link = trace.get("link")
        elif tried:
            text = f"{first} I also tried it {', then '.join(t.label for t in tried)}."
        yield self._reply(state, text, link)

    async def _easiest(self, state: State, names: list[str]) -> str | None:
        """The wish that the user gives up most easily, as the local model reads it in their
        words. None when the model fails: the rules have an order too."""
        said = [text for who, text in state.history if who == "user"][-WISHES_KEPT:]
        by_label = {FILTERS[n]: n for n in names}
        schema = {
            "type": "object",
            "properties": {"give_up": {"enum": list(by_label)}},
            "required": ["give_up"],
            "additionalProperties": False,
        }
        try:
            out, _ = await self.gate.json(give_up_prompt(said), schema, 32)
        except GateError:
            return None
        return by_label[out["give_up"]]

    async def _cheaper(self, state: State) -> AsyncIterator[Event]:
        """Look for a lower price than the ones shown. They stay on screen when there is none."""
        assert state.domain and state.searched
        tool, shown, checked = state.searched, state.results, state.checks
        args, _ = self._args(state, tool)
        price, best = _lowest(shown, _people(args))
        if price is not None:
            was = best.get("price") or best["price_per_night"]
            days = (DAY,) if "Flight" in tool else ()
            changes = [Try(days, {"max_price": str(price - 1)})]
        else:  # a restaurant has a price range, and the dataset lists them from low to high
            slots = self.services[state.domain]["slots"]
            ranges = next(s["possible_values"] for s in slots if s["name"] == RANGE)
            best = min(shown, key=lambda o: ranges.index(o[RANGE]))
            was = best[RANGE]
            changes = [Try(instead={RANGE: r}) for r in reversed(ranges[: ranges.index(was)])]
        for change in changes:
            yield _changed(tool, "for a lower price")
            text, trace = await self._search(state, tool, args, change)
            yield {"type": "step", "step": "tool", "intent": tool, **trace}
            if state.results:
                where = " on these days" if change.other_days else ""
                text = f"The lowest price was {was}. I found less{where}.\n{text}"
                yield self._reply(state, text, trace.get("link"))
                return
        state.results, state.checks = shown, checked
        name = best[SEARCHES[tool][1][0]]
        text = f"I found nothing cheaper. The lowest price is {was}, for {name}."
        yield self._reply(state, text)

    def _take_named_option(self, state: State, message: str, said: Json) -> str | None:
        """A typed booking that names a shown option takes its values, as the Choose button
        does; values the user just gave win. Returns the option's name."""
        assert state.domain
        if not state.searched or state.intents[state.domain] != SEARCHES[state.searched][0]:
            return None
        option = named_option(state.results, state.searched, message)
        if option is None:
            return None
        names = self._names(state.domain)
        state.slots.setdefault(state.domain, {}).update(
            {k: v for k, v in option.items() if k in names and k not in said}
        )
        return option[SEARCHES[state.searched][1][0]]

    def _merge(self, state: State, values: Json, no: Denied) -> None:
        assert state.domain
        slots, values = state.slots.setdefault(state.domain, {}), dict(values)
        avoid = dict(state.avoid.get(state.domain, {}))
        for k in no.cleared | set(values):
            avoid.pop(k, None)
        for k in no.cleared:
            slots.pop(k, None)
        if wish := values.pop("wish", ""):
            new = [*split_wish(no.wish), *split_wish(wish)]
            slots["wish"] = "; ".join(dict.fromkeys(new[-WISHES_KEPT:]))
        elif no.wish:
            slots["wish"] = no.wish
        else:
            slots.pop("wish", None)
        for k, names in no.avoid.items():
            avoid[k] = list(dict.fromkeys([*avoid.get(k, []), *names]))
            if slots.get(k) in avoid[k]:
                del slots[k]
        if "max_price" in no.cleared:
            state.budget = None
        if avoid or state.domain in state.avoid:
            state.avoid[state.domain] = avoid
        for k, v in values.items():
            if isinstance(v, str) and v.strip():
                slots[k] = v.strip()

    async def _plan(self, state: State, changed: bool) -> tuple[str | None, str, Json]:
        """The rules pick the step. When they have none, Gemma writes the answer, and it cannot
        pick a step: its wrong steps were searches in place of an answer (ADR-010)."""
        tool, text = self.rules(state, changed)
        error = "not needed"
        if tool is None and self.llm:
            try:
                reply = await self.llm.chat(self.system, self._messages(state))
                return None, reply.text, {"by": "gemma", "tokens": reply.tokens}
            except LLMError as e:
                error = e.reason
        return tool, text, {"by": "rules", "error": error}

    def rules(self, state: State, changed: bool) -> tuple[str | None, str]:
        if state.domain is None:
            kinds = _and([f"a {d}" for d in self.topics], "or")
            return None, f"I can find {kinds}. What would you like?"
        if not changed:
            text = "I found nothing new to search or book in that message."
            return None, f"{text} Give me a place, a date or another wish."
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
        known = self._borrowed(state) | state.slots.get(state.domain, {})
        lines = [
            f"Topic: {state.domain}. Active intent: {intent or 'none'}.",
            "Known: " + ("; ".join(f"{k}={v}" for k, v in known.items()) or "nothing"),
            *(f"Not: {k}={', '.join(v)}" for k, v in state.avoid.get(state.domain, {}).items()),
        ]
        if intent:
            missing = [s for s in self._required(state.domain, intent) if s not in known]
            lines.append(f"Missing for {intent}: {', '.join(missing) or 'none'}.")
        if state.searched and state.results:
            lines.append("Options shown:\n" + _options(state.searched, state.results))
        return "\n".join(lines)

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
        args, missing = self._args(state, name)
        taken = [
            FACTS.get(k, "{}").format(v) for k, v in self._borrowed(state).items() if k in args
        ]
        trip = f"From your trip: {', '.join(taken)}.\n" if taken else ""
        if missing:
            slot = next(s for s in service["slots"] if s["name"] == missing[0])
            desc = slot["description"]
            return f"{trip}Please tell me the {desc[0].lower()}{desc[1:]}.", {"missing": missing}
        schema = sgd.tool_schema(service, intent)
        try:  # the schema does not have the NEEDS
            jsonschema.validate(
                {k: v for k, v in args.items() if k in schema["properties"]}, schema
            )
        except jsonschema.ValidationError as e:  # extraction is schema-bound; this is a guard
            return "Some details do not fit this booking. Please check them.", {"error": e.message}
        if intent["is_transactional"]:
            state.pending = {"domain": state.domain, "intent": name, "args": args}
            said = "; ".join(f"{k.replace('_', ' ')}: {v}" for k, v in args.items())
            return f"{CONFIRM} {intent['description']}: {said}.", {"args": args}
        text, trace = await self._search(state, name, args)
        return trip + text, trace

    def _borrowed(self, state: State) -> dict[str, str]:
        """What the active topic takes from the rest of the trip."""
        if state.domain is None:
            return {}
        slots = self.services[state.domain]["slots"]
        listed = {s["name"]: s["possible_values"] for s in slots if s["is_categorical"]}
        taken = borrow(state.domain, state.slots, state.budget, state.fare)
        return {k: v for k, v in taken.items() if v in listed.get(k, [v])}

    def _args(self, state: State, name: str) -> tuple[dict[str, str], list[str]]:
        """The arguments of a tool from the state, and the required slots that are missing."""
        assert state.domain
        service, intent = self.services[state.domain], self._intent(state.domain, name)
        known = self._borrowed(state) | state.slots.get(state.domain, {})
        if not intent["is_transactional"]:  # "not Italian" answers the question "which food?"
            known = dict.fromkeys(state.avoid.get(state.domain, {}), sgd.DONTCARE) | known
        listed = {s["name"]: s["possible_values"] for s in service["slots"] if s["is_categorical"]}
        if self.travel and name in LIVE:
            # A chosen live option can have a value that SGD does not list (the airline
            # "Frontier"). It does not filter the next search.
            known = {k: v for k, v in known.items() if v in [*listed.get(k, [v]), sgd.DONTCARE]}
        defaults = {
            k: v for k, v in intent["optional_slots"].items() if k in listed and v != sgd.DONTCARE
        }
        required = self._required(state.domain, name)
        names = [*required, *intent["optional_slots"]]
        args = defaults | {k: known[k] for k in names if k in known}
        return args, [k for k in required if k not in known]

    async def _search(
        self, state: State, name: str, args: dict[str, str], change: Try | None = None
    ) -> tuple[str, Json]:
        """One search. `change`: this is another try in the same turn."""
        assert state.domain
        avoid = state.avoid.get(state.domain, {})
        said = self._borrowed(state) | state.slots.get(state.domain, {})
        asked = {k: v for k, v in args.items() if k in said} | (change.instead if change else {})
        args = change.apply(args) if change else args
        trace: Json = {"args": args}
        if self.travel and name in LIVE:
            found = await self.travel.search(
                name,
                args,
                avoid,
                other_days=change is not None and change.other_days,
                free=change is not None and name != "SearchHotel",
                cheapest=change is not None and "max_price" in change.without,
            )
            then = "Open one on its site to book it."
        else:
            found = Found(search(self.pool.get(name, []), args, avoid), answered=True)
            found.note = "I found no match. Try another place or fewer filters."
            if found.options:  # the sample data says nothing about these wishes
                found.unchecked = [
                    name_wish(k, v, self.currency)
                    for k, value in args.items()
                    if (k in WISHES or k == "wish")
                    and k not in found.options[0]
                    and not (k == "max_price" and amount(found.options[0]))
                    for v in (split_wish(value) if k == "wish" else [value])
                    if v not in (sgd.DONTCARE, "False")
                ]
            then = "Choose one to book it."
        state.results, state.searched, state.checks = found.options, name, []
        state.guess = found.guess
        trace["found"] = len(found.options)
        if found.link:
            trace["link"] = {"site": found.site, "url": found.link}
        read = f"{found.read}\n" if found.read else ""
        if not found.options:
            more = f" Search it on {found.site}." if found.link else ""
            return read + found.note + more, trace | {
                "note": found.note,
                "answered": found.answered,
            }
        if "Flight" in name:
            state.fare = _lowest(found.options, _people(args))[0]
        without = change.without if change else ()
        net = any(BEFORE_TAXES in o.get("price_per_night", "") for o in found.options)
        state.checks = checks(asked, without, found.unchecked, avoid, self.currency, net)
        if found.unchecked:
            trace["unchecked"] = found.unchecked
        return read + _listing(name, found.options, found.unchecked, then), trace

    def _handoff(self, state: State) -> tuple[str, Json]:
        """The site of the option books it: give the link of the one option the slots name."""
        assert state.domain
        known = state.slots.get(state.domain, {})
        names = self._names(state.domain)
        fits = [
            r for r in state.results if all(known.get(k) == v for k, v in r.items() if k in names)
        ]
        if state.searched:
            state.intents[state.domain] = state.searched  # the options stay on screen
        if len(fits) != 1 or state.searched is None:
            first = "Open" if state.results else "Search first, then open"
            return f"{first} the option you want on its site to book it.", {"handoff": None}
        option, key = fits[0], SEARCHES[state.searched][1][0]
        if state.domain == "flight":
            state.fare = amount(option, _people(known))
        link = {"site": option["site"], "url": option["link"]}
        text = f"Open {option[key]} on {option['site']} to book it."
        return text, {"handoff": option[key], "link": link}

    async def select(self, state: State, index: int) -> list[Event]:
        """The user picks a shown option: its values fill the slots, then the booking step runs."""
        if state.domain is None or state.searched is None or not 0 <= index < len(state.results):
            raise IndexError("no such option")
        names = self._names(state.domain)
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

    def confirm(self, state: State, accept: bool, said: str = "") -> list[Event]:
        """The answer to a booking that waits: a button, or the words `said`."""
        pending, state.pending = state.pending, None
        state.history.append(("user", said or ("[confirmed]" if accept else "[cancelled]")))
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
        return self._reply(state, text, link)

    def _reply(self, state: State, text: str, link: Json | None = None) -> Event:
        shown = state.model_dump(exclude={"history"}) | {"borrowed": self._borrowed(state)}
        return {"type": "reply", "text": text, "state": shown} | ({"link": link} if link else {})


def _and(names: list[str], word: str = "and") -> str:
    """ "a hotel or a flight", "restaurants, hotels and flights"."""
    return f" {word} ".join(filter(None, [", ".join(names[:-1]), names[-1]]))


def _changed(tool: str, how: str, by: str = "rules") -> Event:
    """The step before another search in the same turn."""
    return {"type": "step", "step": "plan", "tool": tool, "by": by, "change": how}


def _priced(option: dict[str, str]) -> bool:
    return amount(option) is not None or RANGE in option


def _people(args: dict[str, str]) -> int:
    return to_count(args.get("passengers", "")) or 1


def _lowest(options: list[dict[str, str]], people: int = 1) -> tuple[int | None, dict[str, str]]:
    """The lowest price and its option."""
    priced = [(n, o) for o in options if (n := amount(o, people)) is not None]
    return min(priced, key=lambda p: p[0]) if priced else (None, {})


def _listing(name: str, results: list[dict[str, str]], unchecked: list[str], then: str) -> str:
    admit = f"I could not check: {', '.join(unchecked)}.\n" if unchecked else ""
    return f"{LISTING}\n{_options(name, results)}\n{admit}{then}"


def _options(name: str, results: list[dict[str, str]]) -> str:
    show = SEARCHES[name][1]
    lines = [
        f"{n}. {e[show[0]]}: "
        + ", ".join(f"{k.replace('_', ' ')} {e[k]}" for k in [*DAYS, *show[1:]] if k in e)
        for n, e in enumerate(results, 1)
    ]
    return "\n".join(lines)

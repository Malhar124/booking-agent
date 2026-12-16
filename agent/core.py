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
from agent.llm import LLMError, Reply
from agent.sgd import SEARCHES
from agent.travel import LIVE, NEEDS, WISHES, Found, name_wish
from agent.words import (
    CONFIRM,
    Denied,
    closes,
    denied,
    ground,
    named_option,
    next_intent,
    own_fields,
    split_wish,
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
HANDOFF = {SEARCHES[s][0] for s in LIVE}  # bookings that the site of the option makes
# Fields the user asks for, not properties of an option: the mock search does not filter on them.
ASKED = ("date", "time", "passengers", "party_size", "number_of")
SYSTEM = """You are BookingDesk. You find restaurants, hotels and flights.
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


class Writer(Protocol):
    async def chat(self, system: str, messages: list[tuple[str, str]]) -> Reply: ...


class Search(Protocol):
    async def search(
        self, intent: str, args: dict[str, str], avoid: dict[str, list[str]]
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


def search(
    pool: list[dict[str, str]], args: dict[str, str], avoid: dict[str, list[str]] | None = None
) -> list[dict[str, str]]:
    # shortcut: values are not normalized ("March 5th" vs "2019-03-05"), so dates, times and
    # counts do not filter; every option shows the user's own values. Upgrade: a date parser.
    asked = {k: v for k, v in args.items() if any(a in k for a in ASKED)}
    want = {k: v.lower() for k, v in args.items() if k not in asked and v != sgd.DONTCARE}
    hits = [
        e
        for e in pool
        if all(e[k].lower() == v for k, v in want.items() if k in e)
        and not any(e.get(k) in values for k, values in (avoid or {}).items())
    ]
    return [e | {k: v for k, v in asked.items() if k in e} for e in hits[:SHOWN]]


class Agent:
    def __init__(
        self, ds: sgd.Dataset, gate: JsonSource, llm: Writer | None, travel: Search | None = None
    ) -> None:
        """With no `travel`, flights and hotels also use SGD's sample data (the benches)."""
        self.gate, self.llm, self.travel = gate, llm, travel
        self.services = {
            d: sgd.with_wishes(ds.services[s]) for d, s in sgd.SERVICES.items() if s in ds.services
        }
        self.schemas = {d: sgd.extraction_schema(s) for d, s in self.services.items()}
        self.pool = sgd.results_pool(ds)

    def _names(self, domain: sgd.Domain) -> set[str]:
        """The slots that an option can fill. Its stops are no limit for the next search."""
        return {s["name"] for s in self.services[domain]["slots"]} - set(sgd.LIMITS)

    def _intent(self, domain: sgd.Domain, name: str) -> Json:
        return next(i for i in self.services[domain]["intents"] if i["name"] == name)

    async def turn(self, state: State, message: str) -> AsyncIterator[Event]:
        context = state.history[-1][1] if state.history else ""
        if state.pending and (answer := yes_or_no(message)) is not None:
            for e in self.confirm(state, answer, message):
                yield e
            return
        state.history.append(("user", message))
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
        before = state.model_dump(include={"domain", "intents", "slots", "avoid"})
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
                no = denied(service, values, message, state.slots.get(state.domain))
                values = {k: v for k, v in values.items() if k not in no.cleared | no.dropped}
                kept, dropped = ground(service, values, f"{heard}\n{message}")
                kept = own_fields(service, kept, message) | dict.fromkeys(no.false, "False")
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
        changed = before != state.model_dump(include={"domain", "intents", "slots", "avoid"})
        if not changed:
            state.pending = waited

        tool, text, trace = await self._plan(state, changed)
        yield {"type": "step", "step": "plan", "tool": tool, **trace}
        link = None
        if tool:
            text, trace = await self._act(state, tool)
            link = trace.get("link")
            yield {"type": "step", "step": "tool", "intent": tool, **trace}
        if waited and not changed:
            text += f"\n{WAITS}"
        elif waited and not state.pending:
            text += "\nThe booking that waited was not made."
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
            new = [w for w in [*split_wish(no.wish), wish] if w]
            slots["wish"] = "; ".join(dict.fromkeys(new[-WISHES_KEPT:]))
        elif no.wish:
            slots["wish"] = no.wish
        else:
            slots.pop("wish", None)
        for k, names in no.avoid.items():
            avoid[k] = list(dict.fromkeys([*avoid.get(k, []), *names]))
            if slots.get(k) in avoid[k]:
                del slots[k]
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
                reply = await self.llm.chat(SYSTEM, self._messages(state))
                return None, reply.text, {"by": "gemma", "tokens": reply.tokens}
            except LLMError as e:
                error = e.reason
        return tool, text, {"by": "rules", "error": error}

    def rules(self, state: State, changed: bool) -> tuple[str | None, str]:
        if state.domain is None:
            return None, "I can book a restaurant, a hotel or a flight. What would you like?"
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
        known = state.slots.get(state.domain, {})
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
        known = state.slots.get(state.domain, {})
        avoid = {} if intent["is_transactional"] else state.avoid.get(state.domain, {})
        known = dict.fromkeys(avoid, sgd.DONTCARE) | known  # "not Italian" answers "which food?"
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
                name, args | {k: known[k] for k in NEEDS.get(name, [])}, avoid
            )
            state.results, state.searched = found.options, name
            trace: Json = {"args": args, "found": len(found.options)}
            if found.link:
                trace["link"] = {"site": found.site, "url": found.link}
            if not found.options:
                more = f" Search it on {found.site}." if found.link else ""
                return found.note + more, trace | {"note": found.note}
            if found.unchecked:
                trace["unchecked"] = found.unchecked
            then = "Open one on its site to book it."
            return _listing(name, state.results, found.unchecked, then), trace
        state.results, state.searched = search(self.pool.get(name, []), args, avoid), name
        if not state.results:
            return "I found no match. Try another place or fewer filters.", {
                "args": args,
                "found": 0,
            }
        # The sample data says nothing about these wishes.
        unchecked = [
            name_wish(k, v)
            for k, value in args.items()
            if (k in WISHES or k == "wish") and k not in state.results[0]
            for v in (split_wish(value) if k == "wish" else [value])
            if v not in (sgd.DONTCARE, "False")
        ]
        text = _listing(name, state.results, unchecked, "Choose one to book it.")
        trace = {"args": args, "found": len(state.results)}
        return text, trace | ({"unchecked": unchecked} if unchecked else {})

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
        event = {"type": "reply", "text": text, "state": state.model_dump(exclude={"history"})}
        return event | ({"link": link} if link else {})


def _listing(name: str, results: list[dict[str, str]], unchecked: list[str], then: str) -> str:
    admit = f"I could not check: {', '.join(unchecked)}.\n" if unchecked else ""
    return f"{LISTING}\n{_options(name, results)}\n{admit}{then}"


def _options(name: str, results: list[dict[str, str]]) -> str:
    show = SEARCHES[name][1]
    lines = [
        f"{n}. {e[show[0]]}: "
        + ", ".join(f"{k.replace('_', ' ')} {e[k]}" for k in show[1:] if k in e)
        for n, e in enumerate(results, 1)
    ]
    return "\n".join(lines)

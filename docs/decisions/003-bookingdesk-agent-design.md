# ADR-003: BookingDesk plans in the cloud, extracts locally, and books only on a click

## Status
Accepted. Changed later: the rules plan first (ADR-010), a typed "yes" also books (ADR-012), one
message can run more than one search (ADR-013), and another local model (ADR-014).

## Date
2026-12-15

## Context
BookingDesk is a booking agent for restaurants, hotels and flights that uses SchemaGate as an
add-on. The requirements:

- Only the structured-output part runs on the local model. The planner is Gemma 4 31B
  (`gemma-4-31b-it`) on the Gemini API free tier: 30 requests per minute, 16K tokens per
  minute, 14,400 requests per day. (Since 2026-12-16 the default is `gemini-3.1-flash-lite`:
  ADR-008.)
- The domain is the Schema-Guided Dialogue dataset (SGD, ADR-004). Its services define the
  slots, the intents and which intents book something.
- The Mac is an M3 with 8 GB RAM. One local call takes 2 to 20 s.

## Decision
Each user message runs one turn (`agent/core.py`):

1. **Route.** SchemaGate, local, `{"domain": restaurant|hotel|flight|other}`, 32 tokens.
2. **Extract.** SchemaGate, local, the service's schema built from SGD (`agent/sgd.py`): a
   list of `{slot, value}` pairs, so the model can name the slots in any order. Code keeps an enum slot's value only if SGD lists it. 160 tokens.
3. **Span check and intent.** A free-text value stays only if it appears in the user's message or the
   agent's last message (SGD's own rule for non-categorical slots); a number may appear as its
   word ("two" for 2). After a list of results, a search uses only the user's message: the model
   also copied a restaurant from the list. A booking may still take it ("book the first one").
   An enum value needs a sign
   there: its digit or number word, its name, or a topic word. `dontcare` needs a phrase such
   as "any" or "doesn't matter". Code then picks the intent from the user's words
   (`next_intent`): a booking word, or yes to an agent question that offers a booking, books
   the current search; a search word or another flight kind searches; else the intent stays.
4. **Plan.** Gemma picks one tool name, or answers in text. The tools have no parameters.
   If Gemma fails (no key, 429, 5xx, a tool it was not offered), rules from the SGD schema
   pick the step.
5. **Act.** Code builds the arguments from the state, adds SGD's enum defaults, and checks
   them with jsonschema. A search runs on a pool of SGD's recorded results. The Choose button,
   or a typed booking that names one shown option as whole words (`named_option`), copies the
   option's values; values the user gave in that message win. A booking intent only becomes
   `pending`. The booking happens when the user presses Confirm
   (`POST /v1/agent/sessions/{id}/confirm`).

SchemaGate gets `options.cloud = false` on every call, so its route is cache, then local.

## Alternatives considered
- **Gemma fills the tool arguments.** Arguments an LLM writes can be invented, and every
  argument costs tokens from a 16K-per-minute budget. Rejected: the state already holds the
  values, each one checked by the grammar, SGD's enum lists and the span check.
- **One property per slot** (the first version). Every output was valid, but the grammar
  writes properties in schema order: a user who names the cuisine before the city loses the
  city, because `city` comes first in Restaurants_1. On 120 SGD turns its field F1 after the
  span check was 0.56, against 0.62 for the same schema without the grammar. With pairs it
  rose to 0.71; without the grammar, only 29% of pair outputs were valid and F1 fell to 0.32
  (`bench/results/sgd_extract_superseded.json`). Rejected.
- **Pairs over every slot** (the second version). 70 of its 90 wrong values went to result
  details the user never gives (phone number, price, number of stops) but the agent's last
  message names, so the span check passed them. Extraction now offers only the slots some
  intent takes; no user value in SGD's train split falls outside them. The intent field also
  carries SGD's intent descriptions, because booking requests were read as searches.
  Measured on the same 120 turns, neither change moved the result: F1 0.712 against 0.714,
  intent accuracy 0.35 both times (`pairs_intent_slots` in
  `bench/results/sgd_extract_superseded.json`). The wrong values moved from result slots to
  enum slots, which the span check did not test then: 87 of the 122 wrong values left were
  enum values such as `passengers: 1`. Both changes stay,
  because they cost nothing and remove slots the user never fills. The span check now tests
  enum values too (see Consequences).
- **The local model names the intent** (the third version). Where the user stated an intent,
  it named the right one in 25% to 35% of turns; where the user stated none, it still named
  one in 82 of 200 turns. On 226 saved turns the agent's intent was right after 72.1% of
  them, against 84.1% if it never changed (seed-7 and seed-8 answers in
  `bench/results/sgd_extract.csv` at commits 034f218 and 90cff24). Rejected for a word rule:
  94.2% of all 11,522 SGD turns with an intent (`bench/results/sgd_intent_summary.json`).
  Without the intent field, value F1 on the seed-8 turns is 0.73 against 0.72, and a call
  takes 4.75 s against 5.37 s.
- **An extraction prompt that asks for every value "with all of its words".** On the 14
  seed-8 turns where the model missed values, it raised recall from 0.42 to 0.54, but those
  turns were picked after the misses were seen. On 120 new turns (seed 9) it lost: F1 0.724
  against 0.739, exactly right turns 47.5% against 57.5%, 5.68 s against 5.42 s per call. A
  one-off run, not committed. Rejected; the prompt stays "Fill only the fields that the user
  states or accepts in this message. Copy each value exactly as written."
- **The local model also plans.** It is slower and weaker, and it already runs twice a turn.
  Rejected.
- **Book when the planner says so.** A booking cannot be undone. SGD's own system asks
  CONFIRM and waits for AFFIRM. Rejected in favor of a Confirm button that only code acts on.
- **Gemini 2.x Flash as the planner.** A lower daily request limit on the free tier. Rejected.

## Consequences
- With no `GEMINI_API_KEY` the agent still works on the rules (`/healthz` says
  `"planner": "rules"`). On SGD's gold state the rules take SGD's next step on 98.5% of
  11,125 turns (`bench/results/sgd_planner_rules.json`).
- Gemma sees the last six messages and a state summary. The free tier lets Google use the
  data to improve its products, so send it only SGD-like test conversations.
- The span check drops invented free text and enum values with no sign in the text. On 120
  SGD turns not used to design it (seed 8), it raised field F1 from 0.64 to 0.72 and exactly
  right turns from 38% to 57%, against the free-text-only check on the same answers
  (`pairs_with_intent_seed8` in `bench/results/sgd_extract_superseded.json`). Over all
  12,485 SGD turns it drops 56 of 7,894 correct values (0.7%). Its topic words cover only the
  three SGD services.
- A time may pass the span check in another form ("19:00" for "7 pm", "half past 11 in the
  morning"). The text-only check removed it, and the agent asked for the time again. Of the 602
  24-hour times in SGD's turns, the check kept 176 before and keeps all now. "At 7" still does not
  make 19:00. A time that the agent itself just said can also pass (2026-12-16).
- A date in another form becomes the words that were said. For "January 12th" the local model wrote
  "2022-01-12"; the check removed it, and the agent asked for the date again. The year is the
  model's own, so its text is not kept. On SGD's 757 dates with a month name, written as a 2022 ISO
  date, all keep the right day, and no day passes that was not said (2026-12-16).
- With live options on screen, the agent's words give a value only when they are a question. The local
  model read the cities "EWR" and "Santa Ana" in the agent's text about a flight, and the next search
  was wrong. Code takes the values of a live option, by its name or its place ("the first one")
  (2026-12-16).
- Code answers a message that only says thanks or goodbye. The local model read the city "all" in
  "that is all", and the planner repeated the search. A planner with no tools was worse: it invented
  two restaurants. The word rule closes 1,374 of SGD's 12,485 turns. 7 of these accept a booking
  summary; BookingDesk shows its own summary again in that case (2026-12-16).
- The intent comes from English words chosen for SGD's three services; it is wrong after
  5.8% of SGD turns. The planner's 98.5% uses SGD's intent, so with the rule's intent the
  agent's real step accuracy is lower. ADR-010 has the numbers.
- A typed booking such as "Buy the Delta Airlines flight" used to ask again for values the
  shown option already had. It now takes them, if the message names the option's full name as
  whole words. A plain substring match is wrong on SGD: the restaurant "B" is inside "book",
  and "Toro" is inside "Toronto".
- Sessions lock in one process (`agent/api.py`, `shortcut:` comment). Run one agent process.

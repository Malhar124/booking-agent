# BookingDesk

BookingDesk is a travel agent that you talk to. Write your trip in plain English, and it finds
flights and hotels, with prices in rupees. It compares days, picks a flight and a hotel that fit your
limits, and shows one plan with its total on a map. You change a detail in place, and it searches
again. The sites that sell each part open from the plan: BookingDesk takes no payment.

After the booking it still helps: save a flight from any site, and it says until when you can cancel for
free, compares the price now with the price that you paid, and gives you a calendar file with reminders.

![BookingDesk: a flight from Mumbai to Goa for two travellers, with the details of the trip and a map](docs/bookingdesk.png)

A language model can invent a city, a date or a price. BookingDesk reads a message with rules, builds
each search in code and shows only options that a search returned. For each of your wishes it says
"Met", "Not met" or "Not checked".

`PLANNER=classic` starts the agent of before: a chat that reads a message with a small local model and
shows up to three options for one flight or one hotel. Its structured outputs come from [SchemaGate](#schemagate-the-gateway-under-bookingdesk), the
gateway in this repository. It returns only JSON that is valid against its schema, also when the
cloud is down.

## Setup

Needs an Apple Silicon Mac, `uv` and `pnpm`. uv installs Python 3.11.

```bash
make setup   # uv sync, pnpm install, .env from .env.example, pre-commit hooks
make dev     # BookingDesk :5174, agent :8003, gateway :8000, worker :8002, mock cloud :8001, console :5173
```

The first `make dev` downloads the local model (2.0 GB) and the SGD booking data. Then open
http://localhost:5174 and write, for example, "A nonstop flight from Mumbai to Goa on January
12th, under 6000".

BookingDesk starts without any key. Each key in `.env` adds one part:

| `.env` key | Where to get it | Without it |
|---|---|---|
| `TRAVELPAYOUTS_TOKEN` | Travelpayouts partner account, API token | Each flight search uses HasData credits |
| `HASDATA_API_KEY` | HasData account (free: 1,000 credits a month; a hotel search costs 10, a flight search 15) | A Booking.com search link; no flight options on a day with no recent price |
| `GEMINI_API_KEY` | Google AI Studio | A question that needs no search gets a fixed answer |

With neither travel key, a flight or hotel search gives one link to the same search on Aviasales or
Booking.com. All prices are in rupees. `REGION` (`in`) in `.env` changes which prices the sources
give, and which city wins when two share a name. `GET :8003/healthz` and the app's "Live prices" panel show which keys are on. The first
also shows if the local model is ready (`"model": "ok"`).

## How it works

With `PLANNER=script`, the default, `agent/trip.py` reads the trip from the messages, `agent/script.py`
searches, and `agent/verify.py` checks the plan against each limit. `agent/ledger.py` keeps each fact
with its source, and `agent/audit.py` takes out each sentence that no fact proves (ADR-020). The page
is `desk/src/Desk.tsx`.
The rest of this section is about `PLANNER=classic`.

```
 browser (desk/, :5174) ── message ──> agent (agent/, :8003)

   1. Route     which service?                      SchemaGate, local model
   2. Extract   which values?                       SchemaGate, local model
   3. Check     is each value in the conversation?  code
   4. Plan      which step is next?                 code
   5. Act       ask, search or hand off             Travelpayouts, Google Flights, Google Hotels
   6. Try again a search that found nothing,        code
                with one wish less or on other days
   7. Answer    only when there is no step          Gemini, or a fixed text
```

The services and their fields are Hotels_1 and Flights_1 of the Schema-Guided Dialogue dataset (SGD,
[ADR-004](docs/decisions/004-real-datasets-for-bookingdesk.md)). The benchmarks also use its
Restaurants_1: sample data that the app does not show (`TOPICS` in `.env`). Each message
runs one turn, and the page shows every step of the last answer under "How this answer was made". A
message that only says thanks or goodbye calls no model: code answers it, and the known values stay.
The reasons for this design are in [ADR-003](docs/decisions/003-bookingdesk-agent-design.md) (agent),
[ADR-005](docs/decisions/005-search-and-hand-off.md) (search and hand-off),
[ADR-006](docs/decisions/006-two-tone-desk.md) (page),
[ADR-007](docs/decisions/007-trip-on-a-map.md) (map),
[ADR-024](docs/decisions/024-space-lines-and-presses.md) (space, lines and keys of the page),
[ADR-025](docs/decisions/025-icons-next-to-words.md) (icons and the small text),
[ADR-026](docs/decisions/026-a-hosted-database.md) (the database of the public address),
[ADR-027](docs/decisions/027-log-in-with-google.md) (accounts of a public address),
[ADR-028](docs/decisions/028-open-only-the-main-address.md) (how other people get in),
[ADR-029](docs/decisions/029-security-audit.md) (the security audit and its accepted risks),
[ADR-009](docs/decisions/009-a-backend-that-holds.md) (faults, memory and limits),
[ADR-012](docs/decisions/012-say-what-was-not-checked.md) (honest results),
[ADR-013](docs/decisions/013-a-loop-and-one-trip.md) (more than one search, one trip),
[ADR-014](docs/decisions/014-the-model-that-reads.md) (the local model) and
[ADR-016](docs/decisions/016-rupees-cities-and-checked-wishes.md) (rupees, cities, checked wishes).

1. **Route.** A message with a word for exactly one topic ("hotel", "fly") needs no model. Any other
   message: SchemaGate, local path, `{"domain": "restaurant" | "hotel" | "flight" | "other"}`.
2. **Extract.** SchemaGate, local path, with the service's schema built from SGD: a list of
   `{slot, value}` pairs over the slots an intent takes. Code keeps an enum value only if SGD
   lists it. Code also reads what the model is not asked for: a price limit, the stops, a budget for
   the whole trip, "no" and "not Delta", and wishes with no field ("with a terrace"). When the model
   misses a city, code reads it in "from Bombay to Goa".
3. **Span check and intent.** A free-text value stays only if it appears in the user's message or the
   agent's last message; a number may appear as its word ("two" for 2), and a time in
   another form ("19:00" for "7 pm"). A date in another form becomes the user's words ("January 12th"
   for "2022-01-12"). After a list of results, a search uses only the user's
   message, so "In Oakland" takes no restaurant from the list. After a live search, the agent's words
   count only in a question, so the airport "EWR" does not become a city. An enum value needs a sign there: its
   digit or number word, its name, or a topic word (`wifi` for `has_wifi`). `dontcare` needs a phrase such as "any price"; "is there
   anything under 4k?" is not one, and a city, a day or the nights are never open. Code, not
   the model, picks the intent: a booking word, or yes to an agent question that offers a
   booking, books the current search; a search word searches; anything else keeps the intent.
4. **Plan.** Rules from the SGD schema pick the step
   ([ADR-010](docs/decisions/010-rules-pick-each-step.md)). When a message changes nothing,
   `gemini-3.1-flash-lite` (Gemini API; `GEMMA_MODEL` can name another model, see
   [ADR-008](docs/decisions/008-gemini-as-the-cloud.md)) writes a short answer. It cannot start a search
   or a booking. With no `GEMINI_API_KEY`, or when the model fails, the answer is a fixed text.
5. **Act.** Code builds the tool arguments from the state and checks them with jsonschema.
   - Flights and hotels: a search asks for prices and shows up to 3 options, each with an
     `Open on <site>` link. Flights come from Travelpayouts (recent prices); only when it has none,
     from Google Flights through HasData. Hotels come from Google Hotels through HasData. A flight
     shows its two airports and its stops. A hotel search first asks for the check-in date and the
     number of nights. A booking books nothing: it points at the shown option to open. With no key
     or no result, the agent says why and gives one search link on Aviasales or Booking.com.
   - Cities: a table in the repository answers first ("Bombay", "Gurgaon", "NYC"), then the place service
     of Travelpayouts. A name that the service only guesses is asked, never searched.
   - Each wish has a result for the options shown: met, not met, or not checked ("with a terrace").
     It is met only when the data of each option says it.
   - One trip: a topic takes the place, the dates, the people and the rest of the budget from the
     others when the user did not give them, and the answer says which.
6. **Try again.** When a search finds nothing, the agent searches again with one wish less, a flight
   also on near days: at most 4 searches in a turn, and at most 2 for hotels, which cost credits. The
   local model picks the wish that goes first, and the answer names it. "Is there a cheaper one?"
   searches below the lowest price shown.

- SchemaGate gets `options.cloud = false` and `options.use_cache = false`, so booking values come
  from the local model only. Its cache keeps prompts for 24 hours, and a deleted trip must leave no
  words there.
- Sessions and turns are stored in SQLite (`data/agent.db`), or in Postgres with `DATABASE_URL`.
- When Gemini answers a question, it sees the last six messages. The free tier lets Google use them
  to improve its products, so send test conversations only.
- Live search sends the search values (places, dates, travellers, filters) to Travelpayouts or
  HasData, never the conversation.

## Results on real dialogues

`make bench-sgd`. The cache and planner runs use all 12,485 user turns of the three SGD
services (train split).

| Question | Result | Source |
|---|---|---|
| How much real-world JSON Schema does the grammar compile? | 3,058 of 9,542 JSONSchemaBench schemas (32.0%). Function-call schemas (Glaiveai2K): 87.1%. Kubernetes: 28.9%. Snowplow: 0%. The compiler stops at the first keyword that it does not know; the most common are `pattern` (732 schemas), `format` (529) and a schema in `additionalProperties` (509). | `jsonschemabench_summary.json` |
| Does the exact cache hit on live dialogue? | 1.3% of 12,485 agent requests repeat an earlier prompt exactly. 14.3% would if only the message counted. | `sgd_cache_summary.json` |
| Is a semantic cache safe on booking turns? | At 0.99: 8.1% hit and 2.0% of hits carry the wrong values. At 0.95: 49.1% hit and 25.4% are wrong. | `sgd_cache_summary.json` |
| Does a whole conversation end with the right result? | 66 of 70 with the real local model and a made-up network: 34 of 35 that the work used, and 32 of 35 that nobody read before the score. The agent before that work got 19 of 70. The same author wrote the conversations and the agent, so real users will see more errors ([ADR-012](docs/decisions/012-say-what-was-not-checked.md)). | `conversations.json` |
| Can it plan a whole trip from one goal? | On 50 goals in two wordings, with recorded prices, the fixed rules of `agent/script.py` reach 97 of 100. They are in the app, as the default (`PLANNER=script`). The agent of before (`PLANNER=classic`) reaches 37, and none of those with a flight and a hotel. The author of the goals also wrote the rules that read them, so real users will see more errors ([ADR-017](docs/decisions/017-goals-and-two-baselines.md)). | `goals.json` |
| Does the rule planner take SGD's next step? | 98.5% of 11,125 turns, but only with SGD's correct intent and values. With the agent's own intent rule it is 92.3%, 81.0% of the turns that need a search or a booking, and 64.7% of whole dialogues. | `sgd_planner_rules.json` |
| Does the agent keep SGD's intent (search or book)? | The word rule is right after 94.2% of 11,522 turns, and after 77.3% of the turns where the user states an intent. Never changing the intent gives 84.4%. The local model gave 72.1% on 226 saved turns. | `sgd_intent_summary.json` |
| Are the extracted values right? (120 turns, 40 per service, granite-4.1-3b) | Field F1 0.84 after the span check (precision 0.81, recall 0.88); 71% of turns exactly right; 5.5 s per call. Without the grammar 93% of outputs are valid and F1 is 0.84. The span check dropped 99 values, 97 of them wrong. On 120 other turns: F1 0.86 and 78%, and 0.76 and 63% with Qwen2.5-3B, the model before ([ADR-014](docs/decisions/014-the-model-that-reads.md)). Older prompts and schemas are in the second file. | `sgd_extract_summary.json`, `sgd_extract_superseded.json` |

## Limits

- **Enum values:** an enum value needs a sign in the text. Yes/no and price slots
  use a short topic-word list (`TOPIC` in `agent/words.py`) for the three SGD services only; a
  yes/no slot of a new service never passes until it has an entry. Over all 12,485 SGD turns
  the check drops 56 of 7,894 correct values (0.7%), for example "Delta" for Delta Airlines.
- **Intent:** the intent comes from English words chosen for SGD's three services
  (`next_intent` in `agent/words.py`). It is wrong after 5.8% of SGD turns. A new service or
  language needs its own words.
- **Named options:** a typed booking takes an option's values only if it names the
  option's full name as whole words ("Delta" does not name "Delta Airlines") or its place ("the
  first one", up to the third). Two shown options with the same name name neither, and the agent asks
  for the missing values.
- **Live search:** flight prices come from searches that Travelpayouts users made
  in the last 48 hours, so many days have none: on 20 routes in India, 5.5 of the 31 days of the next
  month had one (median, 2026-12-17). A one-way search there gives
  at most one flight, the cheapest of the day. Its price is for 1 adult, and it ignores the seat
  class. Airports are codes ("EWR"), and only those of the way out. No source filters on refundable
  fares. The search links and two Travelpayouts endpoints are not documented; ADR-005 lists what was
  checked by hand. Hotel and flight search were tested with real keys.
- **Paid searches:** the same hotel or Google Flights search is paid once in 30 minutes, also after a
  restart ([ADR-031](docs/decisions/031-paid-answers-for-all-servers.md)), so a price can be 30 minutes old. After `HASDATA_DAILY_CREDITS` (100) in a day or
  `HASDATA_MONTHLY_CREDITS` (500) in a month, a search gives a link only. HasData itself gives the count
  of the month, for all uses of the key; when it does not answer, there is no paid search.
- **Long searches:** after 100 s a search ends with the plan that it has. A search goes on when its page
  is closed, and the page shows it again after a reload.
- **Hotel prices in India** are before taxes and fees: Google gives no other price there. The page says
  so, also in the result of a limit for one night. The total and the budget have the GST that code adds
  (5% up to ₹7,500 a night, 18% above). It is an estimate (ADR-019).
- **The best plan:** code compares each flight with each hotel for up to three days, and shows the best,
  the cheapest and the fastest plan. A trip with open dates can cost 30 credits (three hotel searches).
  A day that was not searched can be better. What a stop, a rating point and a wish are worth are
  guesses that the user can change ([ADR-021](docs/decisions/021-the-solver.md)).
- **Sources:** each plan names the sources that answered and those that were not checked. No rule sees
  the seller. "Check live price" costs 15 credits, and "Other sellers" up to 45, only when the user asks.
  The seller list was tested with one real round trip ([ADR-022](docs/decisions/022-neutrality.md)).
- **Holidays** are the 17 of central government offices in Delhi, for 2027 only. State holidays are not
  there, and four dates depend on the moon.
- **Free flight prices** are rare on many routes: for 20 routes in February 2027, the median has a
  price for both ways on 1 of 28 days (`bench/results/routes.json`).
- **Google Flights:** the second source costs 15 HasData credits a search, from the credits that
  hotels use too. One real round trip took 48 s, and the agent stops waiting after 60 s. For a round
  trip it gives the way out and the price of both ways; the user chooses the return flight on Google
  Flights. All options of a search have the same link.
- **Dates and words:** `agent/dates.py` reads English dates ("March 5th", "next Friday", "14/01/2027")
  and a few Hindi words in Latin letters ("3 din", "2 log"). It reads no other language. "Back on the
  21st" and "back on Thursday" count from the day to leave. "Monday morning" limits the flight on the
  day to leave ([ADR-033](docs/decisions/033-a-part-of-the-day-is-a-limit.md)). With
  `PLANNER=classic` the local model can miss a value, and the agent then asks for it.
- **Short messages:** `agent/short.py` writes short forms out before the rules read them: "DEL > GOI 18/21
  jan 2pax" is Delhi to Goa, 18 to 21 January, 2 people. The first city is the start. What can mean more
  than one thing ("7pm", "10000") is in the plan as "Not checked"
  ([ADR-034](docs/decisions/034-short-messages-are-written-out.md)).
- **Bookings:** the browser takes the text out of a PDF ticket (`desk/src/pdf.ts`), or the user pastes it, and
  `agent/ticket.py` reads it with rules. It was tested with made-up tickets and one real one, in
  English, so the user checks each field. It reads no photo, no screenshot and no scan, and at most one
  change of planes each way. The free 48 hours are a promise only for a ticket from the airline itself. Nothing watches the price or the flight: the calendar file has the reminders
  ([ADR-035](docs/decisions/035-help-after-the-booking.md)).
- **Wishes in other words:** code reads a wish that starts with a word such as "with" or "near" ("with a
  rooftop jacuzzi"). Other words ("somewhere my grandmother would love") stay in the trip in quotes, and
  the plan shows them as "Not checked"
  ([ADR-032](docs/decisions/032-words-that-no-rule-reads.md)).
- **Towns with no airport:** `agent/cities.py` has a list of towns and the city whose airport they use
  (Hampi: Hubli). A town that is not in the list gets no flight.
- **Help, Privacy and Terms** (`desk/src/Info.tsx`) are drafts: no lawyer has read them. They describe
  `PLANNER=script` only. `CONTACT_EMAIL` puts an address on them, for every visitor to see.
- **Speed:** a conversation of the bench took 8.6 s, about 4 s for each call of the local model. A
  message with no known topic word needs two calls. On a busy computer (load average 32) one answer
  took 40 s.
- **One agent process:** session locks, the Stop key and the Gemini limit live in memory,
  also with a hosted database.
- **Accounts** are off. `LOGIN=google` gives each Google account its own trips and limits, also on a
  public address ([ADR-027](docs/decisions/027-log-in-with-google.md), steps in
  [deploy/README.md](deploy/README.md#log-in-with-google)). `LOGIN=email` does the same with a link that
  goes to the log of the agent, so on this computer only
  ([ADR-023](docs/decisions/023-accounts.md)). With no login, the same limits (100 messages and 60 paid
  credits a day) count for each network address. This computer has no limit.
- **No login:** by default, each program accepts requests from this computer only. Do not put one on a network
  without a login in front of it. [deploy/README.md](deploy/README.md) has the steps for Vercel, in
  use since 2026-12-17, and for a server of your own, not yet used.
- **On Vercel:** there is no lasting disk. `DATABASE_URL` names a Postgres on Supabase that keeps the trips
  and the counts ([ADR-026](docs/decisions/026-a-hosted-database.md)). Without it, both are lost when the
  function stops; the monthly limit holds (ADR-018).
- **Saved conversations:** the database keeps each conversation for `KEEP_DAYS` (30) days after its
  last message, and each booking for as long after its last flight. "Profile" lists the conversations, and
  Delete removes one at once.

## SchemaGate, the gateway under BookingDesk

An application that asks an LLM for JSON needs JSON that matches its schema every time. Cloud
models sometimes return broken JSON or a wrong shape, and cloud APIs fail or rate-limit.
SchemaGate is a gateway that returns output valid against a JSON Schema from three paths: a
cache, a cloud model, and a local 3B model on Apple Silicon. The local model uses a custom
grammar engine that masks every token that would break the schema, so the last path cannot
return invalid JSON. Any application can use it through `POST /v1/generate`.

![Demo: a cloud outage, failover to the local model, the grammar view and a cache hit](docs/demo.gif)

The write-up, with the method and a comparison with Outlines, is [docs/report.md](docs/report.md).

### How the gateway works

```
 client ── POST /v1/generate {prompt, schema, options} ──┐
                                                         v
 ┌──────────────────────── gateway (FastAPI, :8000) ─────────────────────────┐
 │ 1. Canonicalize the schema and compile its grammar. 400 if unsupported.   │
 │ 2. Cache: same schema hash and same prompt (exact mode, the default),     │──hit──> path = cache
 │    or cosine similarity >= the schema's threshold (semantic mode).        │
 │ 3. Cloud, if the circuit breaker is closed. Check the answer with         │──valid─> path = cloud
 │    jsonschema. Error, timeout, bad JSON or a schema error: go to step 4.  │
 │ 4. Local worker (:8002): granite-4.1-3b (4 bit) on MLX, grammar mask      │──SSE──> path = local
 │    on every token. Tokens stream to the client.                           │
 │ 5. Check the answer with jsonschema again, then store it in the cache.    │
 └───────────────────────────────────────────────────────────────────────────┘
   SQLite: requests, cache entries, schemas      numpy index per schema hash
   Mock cloud (:8001): canned answers, or an OpenAI-compatible API, with chaos injection
```

- The circuit breaker opens after 3 failures in 30 s. After 15 s it lets one probe through.
- The local queue holds at most 8 requests. More requests get 429.
- No path returns an answer that fails the jsonschema check (spec 6.2).
- The console (React, :5173) has a Playground, Chaos, Dashboard, Cache and Benchmarks page.
  The Playground shows, for each token, how many vocabulary tokens the mask allowed.

The default `CLOUD_MODE=canned` needs no API key. To use Gemini as the cloud, copy the `CLOUD_*`
values from the comment in `.env.example` and add your key. Your prompts then go to Google
([ADR-008](docs/decisions/008-gemini-as-the-cloud.md)). Open http://localhost:5173, then use the
Chaos page to simulate an outage.

### Gateway results

Apple M3, 8 GB RAM, macOS 26.5.1. The Mac swapped during all runs, so absolute speeds are low.
Every number below comes from a file in `bench/results/`.

| Hypothesis | Result | Verdict |
|---|---|---|
| H1: the grammar gives 100% valid outputs; prompt-only gives less | Ours 180 of 180 (100.0%); prompt-only 153 of 180 (85.0%); unconstrained 0 of 180 (0.0%); Outlines 180 of 180 (100.0%) | Pass |
| H2: the mask adds < 5 ms per token | Per token: p50 0.51 ms, mean 4.90 ms, p99 84 ms | Pass at p50 and mean, fail at p99 |
| H3: per-schema thresholds keep false hits < 1% with a useful hit rate | No threshold from 0.90 to 0.999 does this. At the spec's 0.98, 6.7% of paraphrases hit and 80.5% of hits are wrong. | Fail |
| H4: at 50% cloud failures, every request still gets a valid output | 600 of 600 valid at 50%, and 2,400 of 2,400 over all rates and failure types | Pass |

| Target (spec 4.2) | Measured | Verdict |
|---|---|---|
| Schema-valid rate, all paths | Local with grammar 180 of 180 (100.0%). Failover benchmark 2,400 of 2,400. The cache stores only checked answers. | Pass |
| Cache lookup p99 < 10 ms | Exact mode 3.31 ms. Semantic mode 169 ms (embedding on CPU). | Pass in exact mode (default), fail in semantic mode |
| Cache false-hit rate < 1% | 57% to 100% of hits wrong at every threshold that hits | Fail |
| Mask < 5 ms per token | Per token: p50 0.51 ms, mean 4.90 ms, p99 84 ms | Pass at p50 and mean, fail at p99 |
| Failover < 500 ms after the error | Gateway switch (fake worker): worst p99 60 ms. Real model (demo): 602 and 767 ms, because the first local token waits for the model. | Pass for the switch, fail with the real 3B model on this Mac |
| Local decode speed with and without the mask | Decode p50: 15.3 tok/s with the mask, 15.0 tok/s prompt-only without it | Reported |

#### Grammar engine (H1, H2)

| Condition | Valid | Valid, lenient | Decode tok/s, p50 | Time to first token, p50 | Tokens, mean |
|---|---|---|---|---|---|
| Unconstrained | 0 of 180 (0.0%) | 3 of 180 (1.7%) | 15.3 (±0.4) | 443 ms | 50 |
| Prompt-only | 153 of 180 (85.0%) | 153 of 180 (85.0%) | 15.0 (±0.3) | 875 ms | 33 |
| Ours (mask) | 180 of 180 (100.0%) | 180 of 180 (100.0%) | 15.3 (±0.5) | 864 ms | 30 |
| Outlines 1.3.3 | 180 of 180 (100.0%) | 180 of 180 (100.0%) | 15.3 (±0.3) | 2,147 ms | 31 |

Mask time per token over 180 runs, each repeat with an empty mask cache: p50 0.51 ms, mean 4.90 ms, p99 84 ms. The trie takes 2.15 s to build at startup. ± is half the spread (max minus min) of the value across the 3 repeats.

Unconstrained output almost never matches: the model does not see the schema, so it picks its own keys (3 lenient passes). Of the prompt-only failures, 21 echoed the schema's own structure, 6 wrote JSON with a wrong type or a missing field. The mask removes the whole class: the same prompt with the mask was valid every time.

#### Cache (H3)

290 labelled pairs: 120 paraphrases and 170 hard negatives (negations, changed numbers,
changed entities), embedded with `BAAI/bge-small-en-v1.5` (`bench/scripts/run_cache.py`).
"Wrong hits" is the share of cache hits that return the answer for a different request.

| Threshold | Paraphrases that hit | Hits that are wrong | Hard negatives that hit |
|---|---|---|---|
| 0.90 | 95.0% | 57.0% | 88.8% |
| 0.95 | 33.3% | 68.0% | 50.0% |
| 0.98 (spec) | 6.7% | 80.5% | 19.4% |
| 0.999 | 0.0% | 100% | 5.9% |

A long invoice that differs in one amount scores 0.9999 against the original: one number
barely moves the vector. So the default is exact mode (`CACHE_DEFAULT_THRESHOLD=1.0`), and a
schema can opt in to semantic hits. See [ADR-002](docs/decisions/002-exact-cache-mode-by-default.md).

#### Failover (H4)

50 requests per run, 3 runs per cell, in-process mock cloud and fake worker
(`bench/scripts/run_failover.py`). Failover time is from the cloud error to the first local
token. The `timeout` end-to-end latency includes the 2 s cloud timeout. The fake worker answers
at once, so these numbers are the gateway's switch time. With the real model, the first local
token also waits for the model to read the prompt: 602 and 767 ms in the demo recording, and a
time to first token of 864 ms at p50 in the grammar benchmark.

| Failure type | Valid outputs (all rates) | Answered locally at 10% / 50% / 100% | Failover p99, worst rate | End-to-end p99 at 50% |
|---|---|---|---|---|
| `503` | 100% of 600 | 59% / 88% / 100% | 60 ms | 35 ms |
| `429` | 100% of 600 | 39% / 91% / 100% | 25 ms | 29 ms |
| `timeout` | 100% of 600 | 39% / 97% / 100% | 47 ms | 2,042 ms |
| `invalid_json` | 100% of 600 | 50% / 91% / 100% | 40 ms | 36 ms |

At 10% the local share is well above 10%. Requests arrive faster than one per second, so 3
failures in 30 s come quickly and the breaker opens. That is the intended trade: fewer slow
cloud errors for a short period of local answers.

#### Cost (spec 15.4)

100 prompts, each asked twice with the cache on. A cloud call costs $0.0005
(`CLOUD_COST_PER_REQUEST_USD`); cache and local answers cost nothing. The baseline sends every
request to the cloud and pays only for successful calls.

| Cloud failure rate | Cache / cloud / local answers | Failed | Gateway cost per 1k | All-cloud cost per 1k | All-cloud failures per 1k |
|---|---|---|---|---|---|
| 0% | 100 / 100 / 0 | 0 | $0.2500 | $0.5000 | 0 |
| 10% | 100 / 45 / 55 | 0 | $0.1125 | $0.4500 | 100 |

The cache hits here are exact repeats. With the default exact mode, paraphrases do not hit.

#### Plots

![Grammar: valid rate and decode speed per condition](bench/results/grammar.png)
![Cache: hit rate and wrong-hit rate per threshold](bench/results/cache_sweep.png)
![Failover p99 per failure type and rate](bench/results/failover.png)

### Grammar engine modules

| Module | Job |
|---|---|
| `schema_to_cfg.py` | Compiles the v1 schema subset to grammar nodes. Rejects other keywords with a clear error. |
| `parser.py` | Pushdown parser over bytes. States are immutable tuples, so a copy is free. Also gives the shortest valid completion of any state. |
| `token_trie.py` | Trie of raw token bytes (GPT-2 byte-level BPE mapping). |
| `masker.py` | Walks trie and parser together, prunes invalid subtrees, caches masks per parser state. |
| `sampler.py` | Masked temperature and top-p sampling, and the generation loop. |

Output form: properties in schema order, no additional properties, and no white space except one
space after a colon or a comma. Without that space, a model that prefers `"values": [{"` gave
`"values":[]`: valid JSON, and a wrong answer
([ADR-014](docs/decisions/014-the-model-that-reads.md)). The grammar numbers above were measured with
Qwen2.5-3B, before this space was allowed.

Budget guard: no token may leave fewer tokens than the shortest completion needs. At the end
of the budget the loop emits that completion, so a model that loops inside a string still
ends with valid output.

### Decisions that differ from the gateway spec

- **Vector index:** a numpy flat inner-product index, not `faiss-cpu`. faiss and torch each
  load an OpenMP runtime, and together they crashed the process.
  [ADR-001](docs/decisions/001-numpy-flat-index-instead-of-faiss.md).
- **Cache default:** exact mode (threshold 1.0), not 0.98.
  [ADR-002](docs/decisions/002-exact-cache-mode-by-default.md). `cache_entries` has two extra
  columns: `prompt_hash` (indexed) and `last_similarity`.
- **Parser API:** functional (`advance(state, byte) -> state | None`), with no `copy` method.
  Immutable states make copies free.
- **EOS:** in an accept state, EOS is allowed together with any token that can still extend
  the document. "EOS only" would cut a top-level `12` to `1`.
- **Numbers:** no exponent, at most 15 digits in each part, so floats stay finite.
- **Schema subset:** `anyOf`, `oneOf` and a list of types compile only when the first byte tells
  the choices apart, as for a string and `null`. `$ref` must point into the same schema, and no
  schema may contain itself ([ADR-011](docs/decisions/011-local-references-and-choices.md)).
- **Benchmark scale:** 20 schemas × 3 prompts × 3 repeats, not 50 to 100 schemas × 5 prompts.
  75 schemas × 5 prompts would take about 6 hours on this Mac (this run took 54 minutes).
- **Unconstrained condition:** the prompt asks for JSON but does not show the schema. The
  prompt-only condition shows the schema.
- **Outlines baseline:** in the `baseline` uv dependency group, so a normal install does not
  pull it in. Outlines 1.3.3 builds a new index from the schema on every call, which is part
  of its time to first token.
- **No locust load test:** the failover benchmark drives the app in-process with an HTTP
  client, so it measures the gateway and not the network stack.
- **Frontend:** `react-router` v8 (it replaces `react-router-dom`), TypeScript pinned to 5.9,
  light theme only. API types come from the app's OpenAPI schema, not a running server.
- **pre-commit:** local hooks that run the project's own ruff, mypy and prettier, so the
  versions match CI, and gitleaks (`brew install gitleaks`), so no key goes into a commit.

### Known issues of the gateway

- **dompurify advisory** (1 moderate, 1 high, versions < 3.5.0), reached through
  `monaco-editor`, which pins 3.4.17. The advisories need the `SAFE_FOR_TEMPLATES` option,
  and no Monaco code sets it. Monaco also bundles its own copy, so a pnpm override would not
  change the code that runs. Review again when Monaco ships dompurify 3.5 or on 2027-03-15.
- **Monaco chunk:** 4.1 MB, loaded only on the Playground. Import only the JSON language if
  the first load time matters.
- **Fixed property order:** the grammar writes object properties in schema order. With many
  optional properties the model loses values it would write in another order: on SGD this cut
  field F1 from 0.62 to 0.56 (ADR-003). Use a list of pairs, as BookingDesk does.
- **Mask outliers:** the first mask in a new string state walks the whole trie. Later steps
  in that state are cache hits.

### Future work on the gateway

Spec section 18: recursive schemas, `pattern` through a regex compiler,
speculative decoding with a 0.5B draft model, a complexity router, WebGPU in the browser, and
an NLI check on near-threshold cache hits (ADR-002 names it as the way to make semantic hits
safe). On JSONSchemaBench, `pattern` and `format` are the largest gaps. Optional properties in any
order would remove the property-order issue above.

## Commands

| Command | What it does |
|---|---|
| `make test` | pytest (unit, property-based, brute-force mask checks) and vitest for both apps |
| `make e2e` | Playwright. SchemaGate: outage, local answer, then a cache hit. BookingDesk: a sentence gives a plan, on recorded prices, and each Google account has its own trips. Needs ports 8000 to 8002, 5173, 5175 and 5176 free. |
| `make lint` | ruff with its security rules, mypy (strict) on `gateway`, `agent` and the backup, tsc and prettier for both apps |
| `make types` | Writes `web/openapi.json` from the app and regenerates `web/src/api/schema.ts` |
| `make bench` | All benchmarks, then `summary.json` and the plots. The grammar run takes about 1 hour. |
| `make sgd` | Downloads the SGD booking dialogues into `data/sgd/` (once) |
| `make goals` | How many of the 50 travel goals the app and the fixed script reach. No network, about 15 minutes; `uv run python bench/scripts/run_goals.py --system script` takes a few seconds. |
| `make bench-sgd` | The BookingDesk benchmarks in this README. The conversations take about 10 minutes, the value run about 30. |

Tests use a fake inference backend and a hashing embedder, so CI runs on Linux without MLX.

## Repository layout

| Path | Contents |
|---|---|
| `desk` | BookingDesk app: Vite, React 19, TypeScript, Tailwind 4 |
| `agent` | BookingDesk: SGD data and schemas, Gemma client, turn loop, live search, HTTP API (:8003) |
| `gateway/grammar` | Schema compiler, byte-level pushdown parser, token trie, masker, sampler |
| `gateway/core` | Router, cache, circuit breaker, cloud and local clients, metrics |
| `gateway/api` | FastAPI app: `/v1/generate`, `/v1/generate/stream` (SSE), metrics, cache, chaos, bench |
| `gateway/worker` | Inference worker: MLX backend and a fake backend |
| `gateway/mock_cloud` | Mock cloud with chaos injection (503, 429, timeout, invalid JSON) |
| `web` | SchemaGate console: Vite, React 19, TypeScript, Tailwind 4, shadcn/ui, TanStack Query |
| `bench` | Datasets, travel goals with recorded prices, benchmark scripts, results and plots |
| `docs/decisions` | Architecture decision records |

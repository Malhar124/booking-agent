# ADR-014: granite-4.1-3b reads the messages, and the grammar allows one space

## Status
Accepted. Replaces the choice of Qwen2.5-3B, and "compact JSON only" in the grammar.

## Date
2026-12-16

## Context
The local model reads each message, and in half of the test turns it read at least one value wrong.
Three newer models of about the same size were better on paper. Two questions were open: which local
model, and is one call of a stronger model, for reading and planning together, better than the two
small local calls.

The first runs gave a strange result. Qwen3-4B answered `{"values":[]}` to plain messages such as
"Italian food in San Jose".

## Decision
**The grammar allows one space after a colon and after a comma.** Qwen3-4B wants to write ` [{"` after
`"values":`, with a probability of 1.0. The grammar allowed no space, so the mask removed that token,
and the best one left was `[]}`. The output was valid, and the mask had changed its meaning. This
fault was in SchemaGate and could touch each of its users. More than one space is still refused, so
a model cannot fill its budget with spaces. The list of values is also required in the schema now.

**`mlx-community/granite-4.1-3b-4bit` is the local model.** It reads the most turns right, it is as
fast as the old model, and its licence is Apache 2.0. The licence of Qwen2.5-3B forbids commercial use.

**The cloud does not read messages.** Gemini with one call is the best reader in the test. Then each
message of a user goes to Google, and on the free tier Google may use it. The limits of the free tier
also end the service for the day: they ended this test. A change to it needs a decision of the owner
about privacy and cost, not only a better number.

## Measurements
Full conversations (ADR-012). "Unread" are the 35 conversations that nobody read during the work.

| Reader | Calls | Development (35) | Unread (35) | Seconds a conversation |
|---|---|---|---|---|
| Qwen2.5-3B | small local calls | 30 | 28 | 8.5 |
| Qwen3-4B (2507) | small local calls | 35 | 32 | 14.1 |
| **granite-4.1-3b** | small local calls | 34 | 32 | 8.6 |
| granite-4.1-3b | one for everything | 13 | not run | 18.0 |
| `gemini-3.1-flash-lite` | one for everything | 34 | 34 | 7.9 |
| `gemini-3.1-flash-lite` | small calls | 34 | stopped by the daily limit | 11.7 |

The seconds are those of the half that ran last, for Gemini those of the development half: on the
other half it also waited for its limit of requests (17.9 s).

The difference of 2 conversations between granite and Gemini on 35 is too small to be sure about.

Values on 120 SGD turns that no earlier test used (seed 10), after the span check:

| Model | F1 | Turns fully right | Seconds a call | Peak memory |
|---|---|---|---|---|
| Qwen2.5-3B | 0.76 | 62.5% | 4.8 | 2.3 GB |
| Qwen3-4B (2507) | 0.73 | 67.5% | 6.7 | 2.8 GB |
| **granite-4.1-3b** | **0.86** | **78.3%** | **4.7** | 2.7 GB |

granite on 120 other turns (seed 8), before and after the space: F1 0.84 and 0.84, 70.8% of turns
fully right both times. So the space helped Qwen3-4B and not granite. Without the grammar, granite
gives valid JSON in 93% of the turns and the same F1: for this model the grammar guarantees the form
and does not change the values.

Seconds are from a Mac (M3, 8 GB) that swapped and ran a virtual machine at the same time. Compare
them with each other only.

## Alternatives considered
- **Qwen3-4B.** It is better at one thing: it picks the wish that the user gives up first in 10 of 12
  messages, and granite in 7 (ADR-013). It reads fewer turns right and is slower.
- **Ministral-3-3B.** F1 0.76 and 60% of turns right on seed 8, before the space was allowed.
- **One call of the local model for everything.** It must read the values, the topic and the next step
  at once. On the development half it got 13 of 35 conversations right, against 34 with the small
  calls, and it was slower (18.0 s a conversation). The test ended there.
- **A spaced grammar with any white space.** A model can then write spaces until its budget ends.

## Consequences
- The first start downloads 2.0 GB. A `.env` from before this change still names the old model in
  `LOCAL_MODEL`.
- The published grammar benchmark (H1, H2) is for Qwen2.5-3B and the grammar before this change.
- A wrong answer with a valid form is possible with each mask. A new model needs a look at its empty
  answers before it is trusted.

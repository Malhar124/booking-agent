# ADR-010: The rules pick each step, and Gemini answers questions

## Status
Accepted. Replaces the planning part of ADR-003: Gemini picked each step there.

## Date
2026-12-16

## Context
After the local model has read a message, something must pick the step: search, ask for a missing
detail, propose a booking, or answer. Gemini did that, with fixed rules for a fault of the API. It
took 1 to 5 s for each message, and each message went to Google.

## Decision
The rules pick the step. When they have no step (the message changes nothing, or there is no topic
yet), Gemini writes an answer of at most two sentences. It cannot start a search or a booking. It
sees the options on the screen, and it says that it does not know a fact that is not in the
conversation. With no key, or a fault, a fixed text answers.

`GET /healthz` has `"writer": "gemma" | "rules"` in place of `"planner"`.

## Measurements
| Check | Gemini | Rules |
|---|---|---|
| Correct step on the same 40 SGD turns | 36 | 39 |
| Time for each message | 1 to 5 s | under 1 ms |

On 11,125 SGD turns the rules pick the correct step 98.5% of the time
(`bench/results/sgd_planner_rules.json`). **This number is for the last step only.** The bench gives
the rules the correct intent and the correct values. In the agent, both come from the message. With
the intent that the agent finds itself (`own_intent` in the same file), the result is:

| Turns | Correct step |
|---|---|
| All | 92.3% |
| Turns that need a search or a booking | 81.0% |
| Dialogues in which each step is correct | 64.7% |

So 98.5% says little about what a user gets. ADR-012 has a bench of full conversations for that.

## Alternatives considered
- **Gemini picks and the rules check:** the same wait, and its wrong steps were searches in place of
  an answer, which the rules cannot see as wrong.
- **The local model picks:** tested in ADR-014.

## Consequences
- A search or a booking starts about 1 to 5 s sooner, and its message does not go to Google.
- A step that no rule describes does not happen. A new kind of step needs code.

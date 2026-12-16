# ADR-011: Local references, nullable fields and lists of types in SchemaGate

## Status
Accepted

## Date
2026-12-16

## Context
Other programs write their schemas with tools such as Pydantic. For a nested model Pydantic writes
`$defs` and `$ref`, and for an optional field `anyOf` with `null`. The gateway refused all of them,
so it was of use only for schemas written by hand. It compiled 24.5% of JSONSchemaBench.

## Decision
- `$ref` may point to a place in the same schema. A schema that contains itself is refused.
- `anyOf`, `oneOf` and a list of types compile when the first byte tells the choices apart, as for
  a string and `null`. The parser then never follows two choices at the same time.
- A `$ref` to another address is refused, and no validator can fetch one. Before, the gateway
  checked the values of an `enum` first, and the library `jsonschema` sent a request to the address
  in a `$ref` next to it. A client could make the gateway call an address inside its network.
- A draft 3 schema is refused: its other forms of `type` and `required` gave a 500.

## Measurements
JSONSchemaBench, 9,542 schemas (`bench/results/jsonschemabench_summary.json`):

| | Schemas that compile |
|---|---|
| Before | 24.5% |
| With `$ref` only | 26.0% |
| With all of it | 32.0% |

27,522 random outputs on the schemas that compile were all valid. `$ref` alone adds little, because
most of those schemas also have another keyword that the gateway does not know. The largest ones are
`pattern` (732 schemas), `format` (529) and a schema in `additionalProperties` (509).

## Alternatives considered
- **A grammar library (XGrammar, llguidance):** covers more. This project exists to show how the
  grammar works, so it has its own.
- **Choices that start with the same byte:** need a parser that follows several paths. No schema of
  BookingDesk needs it.

## Consequences
- The usual Pydantic models compile: nested, optional and literal fields.
- Two object shapes in one `anyOf` are refused with a clear error, because both start with `{`.

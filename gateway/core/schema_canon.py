"""Schema canonicalization, hashing and the grammar cache (spec 6.2, steps 1 and 2)."""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from typing import Any

from jsonschema.protocols import Validator
from jsonschema.validators import Draft202012Validator, validator_for

from gateway.grammar.schema_to_cfg import Node, compile_schema


def canonical_json(schema: Any) -> str:
    return json.dumps(schema, sort_keys=True, separators=(",", ":"))


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@lru_cache(maxsize=256)
def grammar_for(canonical: str) -> Node:
    """Compiles once per schema. Raises SchemaError for unsupported schemas."""
    return compile_schema(json.loads(canonical))


@lru_cache(maxsize=256)
def _validator(canonical: str) -> Validator:
    schema = json.loads(canonical)
    return validator_for(schema, default=Draft202012Validator)(schema)


def is_valid(output: Any, canonical: str) -> bool:
    """The final check on every path (spec 6.2 step 7), also after constrained decoding."""
    return bool(_validator(canonical).is_valid(output))

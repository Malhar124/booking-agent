"""Schema canonicalization, hashing and the grammar cache (spec 6.2, steps 1 and 2)."""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from typing import Any

from jsonschema.protocols import Validator
from referencing.exceptions import Unresolvable

from gateway.grammar.schema_to_cfg import Node, compile_schema, validator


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
    return validator(json.loads(canonical))


def is_valid(output: Any, canonical: str) -> bool:
    """The final check on every path (spec 6.2 step 7), also after constrained decoding."""
    try:
        return bool(_validator(canonical).is_valid(output))
    except Unresolvable:  # an external "$ref" that no valid answer needs
        return False

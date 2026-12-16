"""Compile the supported JSON Schema subset (spec section 8.1) to grammar nodes.

The grammar describes one output form only: compact JSON, properties in schema order,
optional properties present or absent, and no additional properties.
"""

from __future__ import annotations

import json
from typing import Any

from jsonschema.exceptions import SchemaError as _JsonSchemaError
from jsonschema.protocols import Validator
from jsonschema.validators import Draft202012Validator, validator_for
from referencing import Registry
from referencing.exceptions import Unresolvable

_ANNOTATIONS = {"$schema", "$id", "$comment", "title", "description", "default", "examples"}
_KEYWORDS = _ANNOTATIONS | {
    "type",
    "properties",
    "required",
    "enum",
    "const",
    "items",
    "minItems",
    "maxItems",
    "additionalProperties",
}
# The most tokens that a request may ask for; a byte is at most one token.
MAX_SHORTEST = 4096
_TYPES = {"object", "array", "string", "number", "integer", "boolean", "null"}


class SchemaError(ValueError):
    """The schema is invalid, unsatisfiable, or outside the supported subset."""


class Node:
    __slots__ = ("shortest",)
    shortest: bytes  # the shortest valid serialization of this node


class Str(Node):
    __slots__ = ()

    def __init__(self) -> None:
        self.shortest = b'""'


class Num(Node):
    __slots__ = ("integer",)

    def __init__(self, integer: bool) -> None:
        self.integer = integer
        self.shortest = b"0"


class Lit(Node):
    """A fixed set of serialized values: enum, const, boolean or null."""

    __slots__ = ("values",)

    def __init__(self, values: tuple[bytes, ...]) -> None:
        self.values = values
        self.shortest = min(values, key=len)


class Arr(Node):
    __slots__ = ("item", "min_items", "max_items", "cap")

    def __init__(self, item: Node, min_items: int, max_items: int | None) -> None:
        self.item, self.min_items, self.max_items = item, min_items, max_items
        # The parser clamps its item count to cap: counts above it behave the same,
        # so equal states hash equal and share one cached mask.
        self.cap = min_items if max_items is None else max_items
        self.shortest = b"[" + b",".join([item.shortest] * min_items) + b"]"


class Obj(Node):
    __slots__ = ("keys", "children", "own", "cand_at", "can_close")

    def __init__(self, keys: list[bytes], children: list[Node], required: list[bool]) -> None:
        n = len(keys)
        self.keys = tuple(keys)  # each is the encoded name plus ':', so keys are prefix-free
        self.children = tuple(children)
        # own[i]: what property i adds to the shortest output (nothing when optional).
        self.own = tuple(
            b"," + keys[i] + children[i].shortest if required[i] else b"" for i in range(n)
        )
        can_close, stop = [True] * (n + 1), [n - 1] * (n + 1)
        for i in range(n - 1, -1, -1):
            can_close[i] = can_close[i + 1] and not required[i]
            stop[i] = i if required[i] else stop[i + 1]
        self.can_close = tuple(can_close)
        # cand_at[j]: properties that can come next. Optional ones can be skipped, but not
        # past the first required one. Ranges keep this linear in the property count.
        self.cand_at = tuple(range(j, stop[j] + 1) for j in range(n + 1))
        self.shortest = b"{" + self.tail(0).removeprefix(b",")

    def tail(self, j: int) -> bytes:
        """Shortest bytes that close the object when properties j.. are still open."""
        return b"".join(self.own[j:]) + b"}"

    def suffix(self, i: int) -> bytes:
        """Shortest bytes after the key of property i up to the end of the object."""
        return self.children[i].shortest + self.tail(i + 1)


def validator(schema: Any) -> Validator:
    """The validator of the schema's own draft. The empty registry matters: by default jsonschema
    sends a request to each external "$ref", so a schema could make the gateway call any address."""
    cls = validator_for(schema, default=Draft202012Validator)
    return cls(schema, registry=Registry())


def compile_schema(schema: Any) -> Node:
    """Compile a JSON Schema to a grammar node. Raises SchemaError for anything unsupported."""
    if not isinstance(schema, dict):
        raise SchemaError("#: schema must be a JSON object")
    root = validator(schema)
    try:
        root.check_schema(schema)
    except _JsonSchemaError as e:
        raise SchemaError(f"invalid JSON Schema: {e.message}") from e
    return _compile(schema, "#", root)


def _compile(s: Any, path: str, root: Validator) -> Node:
    if not isinstance(s, dict):
        raise SchemaError(f"{path}: schema must be a JSON object")
    unsupported = sorted(set(s) - _KEYWORDS)
    if unsupported:
        raise SchemaError(f"{path}: unsupported keyword(s): {', '.join(unsupported)}")
    if s.get("additionalProperties", False) is not False:
        raise SchemaError(f"{path}: only 'additionalProperties: false' is supported")
    t = s.get("type")
    if t is not None and not (isinstance(t, str) and t in _TYPES):
        raise SchemaError(f"{path}: 'type' must be one of {sorted(_TYPES)}; lists are unsupported")
    if "enum" in s or "const" in s:
        return _literal(s, path, root)
    if t is None:
        raise SchemaError(f"{path}: schema needs 'type', 'enum' or 'const'")
    if t == "string":
        return Str()
    if t in ("number", "integer"):
        return Num(integer=t == "integer")
    if t == "boolean":
        return Lit((b"true", b"false"))
    if t == "null":
        return Lit((b"null",))
    if t == "array":
        return _array(s, path, root)
    return _object(s, path, root)


def _literal(s: dict[str, Any], path: str, root: Validator) -> Lit:
    candidates = s["enum"] if "enum" in s else [s["const"]]
    # Keep only values valid against the whole node, so type + enum + const combine correctly.
    node = root.evolve(schema=s)
    try:
        values = dict.fromkeys(_encode(v, path) for v in candidates if node.is_valid(v))
    except Unresolvable as e:
        raise SchemaError(f"{path}: a '$ref' cannot be resolved: {e}") from e
    if not values:
        raise SchemaError(f"{path}: no 'enum'/'const' value is valid for this schema")
    return Lit(tuple(values))


def _array(s: dict[str, Any], path: str, root: Validator) -> Arr:
    if not isinstance(s.get("items"), dict):
        raise SchemaError(f"{path}: arrays need 'items' as one schema object")
    lo = int(s.get("minItems", 0))
    hi = None if s.get("maxItems") is None else int(s["maxItems"])
    if hi is not None and hi < lo:
        raise SchemaError(f"{path}: maxItems is below minItems")
    item = _compile(s["items"], f"{path}/items", root)
    if lo * (len(item.shortest) + 1) > MAX_SHORTEST:  # before it is built: it can fill the memory
        raise SchemaError(f"{path}: the shortest valid output is over {MAX_SHORTEST} bytes")
    return Arr(item, lo, hi)


def _object(s: dict[str, Any], path: str, root: Validator) -> Obj:
    props: dict[str, Any] = s.get("properties", {})
    required = set(s.get("required", []))
    missing = sorted(required - set(props))
    if missing:
        raise SchemaError(f"{path}: required properties not in 'properties': {missing}")
    children = [_compile(v, f"{path}/properties/{k}", root) for k, v in props.items()]
    keys = [_encode(k, path) + b":" for k in props]
    return Obj(keys, children, [k in required for k in props])


def _encode(value: Any, path: str) -> bytes:
    try:
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except ValueError as e:
        raise SchemaError(f"{path}: value {value!r} is not valid JSON") from e
    try:
        return text.encode()
    except UnicodeEncodeError:  # lone surrogates: use \uXXXX escapes instead
        return json.dumps(value, separators=(",", ":")).encode()

"""Compile the supported JSON Schema subset (spec section 8.1) to grammar nodes.

The grammar describes one output form only: JSON on one line, properties in schema order,
optional properties present or absent, and no additional properties.

A "$ref" points into the same schema and is not recursive. The choices of "anyOf", "oneOf" and a
list of types must differ in their first byte, as a string and null do. So the parser never has to
follow two choices at the same time. This is the form that Pydantic writes (ADR-011).
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import unquote

from jsonschema.exceptions import SchemaError as _JsonSchemaError
from jsonschema.protocols import Validator
from jsonschema.validators import Draft3Validator, Draft202012Validator, validator_for
from referencing import Registry
from referencing.exceptions import Unresolvable

_ANNOTATIONS = {
    "$schema",
    "$id",
    "id",  # "$id" of draft 4
    "$comment",
    "$defs",  # read when a "$ref" points there
    "definitions",
    "title",
    "description",
    "default",
    "examples",
    "readOnly",
    "writeOnly",
    "deprecated",
}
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
    "$ref",
    "anyOf",
    "oneOf",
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


class Alt(Node):
    """A choice of nodes. The first byte of the value says which one."""

    __slots__ = ("by_byte",)

    def __init__(self, by_byte: dict[int, Node]) -> None:
        self.by_byte = by_byte
        self.shortest = min((n.shortest for n in by_byte.values()), key=len)


def _first_bytes(node: Node) -> set[int]:
    if isinstance(node, Str):
        return set(b'"')
    if isinstance(node, Num):
        return set(b"-0123456789")
    if isinstance(node, Lit):
        return {v[0] for v in node.values}
    if isinstance(node, Arr):
        return set(b"[")
    if isinstance(node, Obj):
        return set(b"{")
    assert isinstance(node, Alt)
    return set(node.by_byte)


class _Root:
    """The whole schema, which each local "$ref" points into."""

    def __init__(self, schema: dict[str, Any], validator: Validator) -> None:
        self.schema, self.validator = schema, validator
        self.nodes: dict[str, Node | None] = {}  # "$ref" -> its node; None while it compiles
        self.inner_id = ""  # where an inner "$id" is: it changes what a "$ref" means


def validator(schema: Any) -> Validator:
    """The validator of the schema's own draft. The empty registry matters: by default jsonschema
    sends a request to each external "$ref", so a schema could make the gateway call any address."""
    cls = validator_for(schema, default=Draft202012Validator)
    return cls(schema, registry=Registry())


def compile_schema(schema: Any) -> Node:
    """Compile a JSON Schema to a grammar node. Raises SchemaError for anything unsupported."""
    if not isinstance(schema, dict):
        raise SchemaError("#: schema must be a JSON object")
    root = _Root(schema, validator(schema))
    if isinstance(root.validator, Draft3Validator):  # its "type" and "required" have other forms
        raise SchemaError("#: draft 3 is unsupported")
    _check(schema, root)
    node = _compile(schema, "#", root)
    if root.nodes and root.inner_id:
        raise SchemaError(f"{root.inner_id}: '$ref' with an '$id' inside the schema is unsupported")
    return node


def _check(schema: Any, root: _Root) -> None:
    try:
        root.validator.check_schema(schema)
    except _JsonSchemaError as e:
        raise SchemaError(f"invalid JSON Schema: {e.message}") from e


def _compile(s: Any, path: str, root: _Root) -> Node:
    if not isinstance(s, dict):
        raise SchemaError(f"{path}: schema must be a JSON object")
    unsupported = sorted(set(s) - _KEYWORDS)
    if unsupported:
        raise SchemaError(f"{path}: unsupported keyword(s): {', '.join(unsupported)}")
    if s.get("additionalProperties", False) is not False:
        raise SchemaError(f"{path}: only 'additionalProperties: false' is supported")
    if path != "#" and not all(str(s.get(k, "#")).startswith("#") for k in ("$id", "id")):
        root.inner_id = path
    for word in ("$ref", "anyOf", "oneOf"):
        if word in s:
            # shortcut: each one alone. Upgrade: add the other keywords to each choice.
            if others := sorted(set(s) - _ANNOTATIONS - {word}):
                raise SchemaError(f"{path}: {', '.join(others)} cannot be used with '{word}'")
            if word == "$ref":
                return _ref(s[word], path, root)
            return _choice(
                [_compile(c, f"{path}/{word}/{n}", root) for n, c in enumerate(s[word])], path
            )
    t = s.get("type")
    if "enum" in s or "const" in s:
        return _literal(s, path, root)
    if t is None:
        raise SchemaError(f"{path}: schema needs 'type', 'enum', 'const', '$ref' or 'anyOf'")
    if isinstance(t, list):
        one = [x for x in t if x != "integer" or "number" not in t]  # a number can be an integer
        return _choice([_compile(s | {"type": x}, path, root) for x in one], path)
    if t not in _TYPES:
        raise SchemaError(f"{path}: 'type' must be one of {sorted(_TYPES)}")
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


def _ref(ref: Any, path: str, root: _Root) -> Node:
    if not (isinstance(ref, str) and ref.startswith("#/")):
        raise SchemaError(f"{path}: only '#/...' is supported as '$ref'")
    if ref not in root.nodes:  # once: definitions that use each other would multiply the work
        target: Any = root.schema
        for part in unquote(ref[2:]).split("/"):
            key = part.replace("~1", "/").replace("~0", "~")
            if isinstance(target, list):
                target = dict(enumerate(target)).get(int(key)) if key.isdecimal() else None
            else:
                target = target.get(key) if isinstance(target, dict) else None
        if target is None:
            raise SchemaError(f"{path}: '$ref' {ref!r} points to nothing")
        _check(target, root)  # it can be in a place that the check of the whole schema skips
        root.nodes[ref] = None
        root.nodes[ref] = _compile(target, ref, root)
    node = root.nodes[ref]
    if node is None:
        raise SchemaError(f"{path}: '$ref' {ref!r} is recursive, which is unsupported")
    return node


def _choice(nodes: list[Node], path: str) -> Node:
    by_byte: dict[int, Node] = {}
    for node in nodes:
        for b in _first_bytes(node):
            if b in by_byte:
                raise SchemaError(f"{path}: two choices start the same ({chr(b)}): unsupported")
            by_byte[b] = node
    return Alt(by_byte)


def _literal(s: dict[str, Any], path: str, root: _Root) -> Lit:
    candidates = s["enum"] if "enum" in s else [s["const"]]
    # Keep only values valid against the whole node, so type + enum + const combine correctly.
    node = root.validator.evolve(schema=s)
    try:
        values = dict.fromkeys(_encode(v, path) for v in candidates if node.is_valid(v))
    except Unresolvable as e:
        raise SchemaError(f"{path}: a '$ref' cannot be resolved: {e}") from e
    if not values:
        raise SchemaError(f"{path}: no 'enum'/'const' value is valid for this schema")
    return Lit(tuple(values))


def _array(s: dict[str, Any], path: str, root: _Root) -> Arr:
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


def _object(s: dict[str, Any], path: str, root: _Root) -> Obj:
    props: dict[str, Any] = s.get("properties", {})
    required = set(s.get("required", []))
    missing = sorted(required - set(props))
    if missing:
        raise SchemaError(f"{path}: required properties not in 'properties': {missing}")
    children = [_compile(v, f"{path}/properties/{k}", root) for k, v in props.items()]
    keys = [_encode(k, path) + b":" for k in props]
    size = sum(len(c.shortest) for k, c in zip(props, children, strict=True) if k in required)
    if size > MAX_SHORTEST:  # before it is built: each level of "$ref" can double it
        raise SchemaError(f"{path}: the shortest valid output is over {MAX_SHORTEST} bytes")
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

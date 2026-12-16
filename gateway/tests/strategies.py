"""Shared test data: a small byte-level vocabulary and random schemas in the v1 subset."""

from hypothesis import strategies as st

# Every single byte (byte-level BPE guarantees these) plus tokens that cross grammar boundaries.
MULTI = [
    b'{"',
    b'"}',
    b'":',
    b'",',
    b'","',
    b'"},',
    b'"}]',
    b"},{",
    b"[{",
    b"}]",
    b"]}",
    b"[]",
    b"{}",
    b'""',
    b"true",
    b"false",
    b"null",
    b"tr",
    b"ue",
    b"12",
    b"0.",
    b".5",
    b"-1",
    b"00",
    b"abc",
    b" the",
    b"\\n",
    b"\\u",
    b"\\ud8",
    b"00e9",
    b"\xc3\xa9",
    b"\xe4\xb8",
    b"\xad",
    b"\xe4\xb8\xad",
    b"\xf0\x9f",
    b"\x98\x80",
    b'"\xc3',
    b'"a',
    b'":"',
    b'":{',
    b'":[',
    b'":1',
    b'\\"',
    b'a"',
    b"1,",
    b"1]",
    b"],",
    b'"\n',
]
TOKENS: list[bytes | None] = [bytes([b]) for b in range(256)] + MULTI + [None, None]
CONTROL = len(TOKENS) - 2  # a chat-template token: always masked
EOS = len(TOKENS) - 1
LOGITS_SIZE = len(TOKENS) + 3  # models pad the output layer past the tokenizer size

_TEXT = st.text(alphabet='ab"\\\u00e9\u4e2d\n\U0001f600', max_size=3)
_SCALAR = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(-1000, 1000),
    st.floats(allow_nan=False, allow_infinity=False, width=32),
    _TEXT,
)
_LEAF = st.one_of(
    st.sampled_from([{"type": t} for t in ("string", "number", "integer", "boolean", "null")]),
    st.lists(_SCALAR, min_size=1, max_size=4).map(lambda v: {"enum": v}),
    _SCALAR.map(lambda v: {"const": v}),
)


def _array(item: st.SearchStrategy[dict]) -> st.SearchStrategy[dict]:
    def build(item: dict, lo: int, extra: int | None) -> dict:
        s = {"type": "array", "items": item, "minItems": lo}
        return s if extra is None else {**s, "maxItems": lo + extra}

    return st.builds(build, item, st.integers(0, 2), st.none() | st.integers(0, 2))


def _object(child: st.SearchStrategy[dict]) -> st.SearchStrategy[dict]:
    def with_required(props: dict) -> st.SearchStrategy[dict]:
        req = st.lists(st.sampled_from(sorted(props)), unique=True) if props else st.just([])
        extra = st.sampled_from([{}, {"additionalProperties": False}])
        return st.builds(
            lambda r, e: {"type": "object", "properties": props, "required": r, **e}, req, extra
        )

    return st.dictionaries(_TEXT, child, max_size=4).flatmap(with_required)


_TYPE_LIST = st.lists(
    st.sampled_from(["string", "number", "integer", "boolean", "null"]), min_size=1, unique=True
).map(lambda t: {"type": t})


def _nested(child: st.SearchStrategy[dict]) -> st.SearchStrategy[dict]:
    plain = _array(child) | _object(child)
    return plain | plain.map(lambda s: {"anyOf": [s, {"type": "null"}, {"type": "string"}]})


def _pair_of_refs(schema: dict) -> dict:
    ref = {"$ref": "#/$defs/x"}
    two = {"type": "object", "properties": {"a": ref, "b": ref}, "required": ["a"]}
    return {**two, "$defs": {"x": schema}}


_TREES = st.recursive(_LEAF | _TYPE_LIST, _nested, max_leaves=8)
SCHEMAS = _TREES | _TREES.map(_pair_of_refs)

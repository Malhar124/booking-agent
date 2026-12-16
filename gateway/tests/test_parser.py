import json

import jsonschema
import pytest

from gateway.grammar.parser import advance, advance_bytes, initial, is_accept, shortest_completion
from gateway.grammar.schema_to_cfg import compile_schema
from gateway.tests.test_schema_to_cfg import ORDER


def accepts(schema, text: str | bytes) -> bool:
    data = text.encode() if isinstance(text, str) else text
    state = advance_bytes(initial(compile_schema(schema)), data)
    return state is not None and is_accept(state)


@pytest.mark.parametrize(
    "text",
    [
        '{"item":"blue shirt","quantity":2,"size":"M","city":"Pune"}',
        '{"item":"a\\"b\\\\c\\n\\u00e9\\uD7FF","quantity":-10,"size":"XL","city":"\u4e2d\U0001f600"}',
    ],
)
def test_accepts_valid_compact_json(text):
    assert accepts(ORDER, text)


def test_accepts_one_space_after_a_colon_or_a_comma():
    """Qwen3-4B writes ` [{"` after a colon. With no space allowed, its best token was `[]`."""
    s = {"type": "object", "properties": {"a": {"type": "array", "items": {"type": "integer"}}}}
    s["properties"]["b"] = {"type": "string"}
    for ok in ('{"a": [1, 2], "b": "x"}', '{"a":[1, 2],"b": "x"}', '{"a": []}'):
        assert accepts(s, ok)
    for bad in ('{"a":  []}', '{"a": [1,  2]}', '{"a": [1 ]}', '{ "a": []}', '{"a" : []}', " {}"):
        assert not accepts(s, bad)


@pytest.mark.parametrize(
    "text",
    [
        '{"item":"x","quantity":2,"size":"M"}',
        '{"quantity":2,"item":"x","size":"M","city":"P"}',
        '{"item":"x","quantity":2.5,"size":"M","city":"P"}',
        '{"item":"x","quantity":02,"size":"M","city":"P"}',
        '{"item":"x","quantity":2,"size":"XXL","city":"P"}',
        '{"item":"x",  "quantity":2,"size":"M","city":"P"}',
        '{"item":"x","quantity":2,"size":"M","city":"P","extra":1}',
        '{"item":"x","quantity":2,"size":"M","city":"P"}}',
        '{"item":"\\ud800","quantity":2,"size":"M","city":"P"}',
        '{"item":"\\x","quantity":2,"size":"M","city":"P"}',
        '{"item":"x","quantity":2,"size":"M","city":"P"',
    ],
)
def test_rejects_invalid_or_non_canonical_json(text):
    assert not accepts(ORDER, text)


def test_strings_reject_raw_control_bytes_and_invalid_utf8():
    s = {"type": "string"}
    assert accepts(s, '"\u4e2d"'.encode())
    assert not accepts(s, b'"a\nb"')
    assert not accepts(s, b'"\xc0\xaf"')  # overlong
    assert not accepts(s, b'"\xed\xa0\x80"')  # encoded surrogate
    assert not accepts(s, b'"\xe4\xb8"')  # truncated sequence


def test_optional_properties_can_be_skipped_but_keep_schema_order():
    props = {k: {"type": "integer"} for k in "abc"}
    s = {"type": "object", "properties": props, "required": ["c"]}
    for ok in ('{"c":1}', '{"a":1,"c":2}', '{"b":1,"c":2}', '{"a":1,"b":2,"c":3}'):
        assert accepts(s, ok)
    for bad in ('{"b":1,"a":2,"c":3}', "{}", '{"a":1}', '{"c":1,"a":2}'):
        assert not accepts(s, bad)


def test_array_item_limits():
    s = {"type": "array", "items": {"type": "boolean"}, "minItems": 1, "maxItems": 2}
    assert accepts(s, "[true]")
    assert accepts(s, "[true,false]")
    for bad in ("[]", "[true,true,true]", "[true,]", "[,true]"):
        assert not accepts(s, bad)


def test_numbers_allow_sign_and_fraction_but_not_exponent_or_unbounded_digits():
    n = {"type": "number"}
    for ok in ("-0", "0.5", "12.25", "1" * 15, "1." + "1" * 15):
        assert accepts(n, ok)
    for bad in ("1.", ".5", "1e5", "-", "01", "1" * 16, "1." + "1" * 16):
        assert not accepts(n, bad)


def test_enum_values_that_prefix_each_other():
    assert accepts({"enum": [1, 12]}, "1")
    assert accepts({"enum": [1, 12]}, "12")
    assert not accepts({"enum": [1, 12]}, "123")
    assert accepts({"type": "array", "items": {"enum": [1, 12]}}, "[1,12,1]")


def test_top_level_number_accepts_and_can_still_continue():
    state = advance(initial(compile_schema({"type": "integer"})), ord("1"))
    assert state is not None and is_accept(state)
    assert advance(state, ord("2")) is not None


@pytest.mark.parametrize(
    ("schema", "doc"),
    [
        (ORDER, '{"item":"\\u00e9\u4e2d","quantity":-12,"size":"XL","city":"\\n"}'),
        (
            {
                "type": "object",
                "properties": {
                    "rows": {
                        "type": "array",
                        "minItems": 3,
                        "items": {
                            "type": "object",
                            "properties": {"x": {"type": "number"}, "y": {"enum": [[1], "ab"]}},
                            "required": ["y"],
                        },
                    },
                    "ok": {"type": "boolean"},
                },
                "required": ["rows", "ok"],
            },
            '{"rows":[{"x":-1.5,"y":"ab"},{"y":[1]},{"y":"ab"}],"ok":false}',
        ),
    ],
)
def test_shortest_completion_finishes_every_prefix_with_a_valid_document(schema, doc):
    node = compile_schema(schema)
    assert shortest_completion(initial(node)) == node.shortest
    for data in (doc.encode(), json.dumps(json.loads(doc), ensure_ascii=False).encode()):
        for i in range(len(data) + 1):
            state = advance_bytes(initial(node), data[:i])
            assert state is not None
            full = data[:i] + shortest_completion(state)
            assert accepts(schema, full), full
            jsonschema.validate(json.loads(full), schema)


def test_objects_with_many_optional_properties_compile_and_parse():
    # Per-index candidate tuples made this quadratic: 3,000 properties took 11 s.
    props = {f"p{i}": {"type": "null"} for i in range(3_000)}
    assert accepts({"type": "object", "properties": props}, '{"p3":null,"p2999":null}')

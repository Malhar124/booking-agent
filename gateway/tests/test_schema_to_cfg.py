import pytest

from gateway.core.schema_canon import canonical_json, is_valid
from gateway.grammar.schema_to_cfg import Lit, Obj, SchemaError, compile_schema

ORDER = {
    "type": "object",
    "properties": {
        "item": {"type": "string"},
        "quantity": {"type": "integer"},
        "size": {"enum": ["S", "M", "L", "XL"]},
        "city": {"type": "string"},
    },
    "required": ["item", "quantity", "size", "city"],
}


def test_spec_example_compiles_to_object_with_shortest_output_in_schema_order():
    node = compile_schema(ORDER)
    assert isinstance(node, Obj)
    assert node.shortest == b'{"item":"","quantity":0,"size":"S","city":""}'


def test_the_shortest_output_has_a_limit():
    def nulls(count):
        return {"type": "array", "items": {"type": "null"}, "minItems": count}

    assert len(compile_schema(nulls(819)).shortest) == 4096  # "null," 819 times, and "["
    with pytest.raises(SchemaError, match="over 4096 bytes"):
        compile_schema(nulls(820))


def test_shortest_object_output_omits_optional_properties():
    schema = {"type": "object", "properties": {"a": {"type": "string"}, "b": {"type": "null"}}}
    assert compile_schema(schema).shortest == b"{}"


def test_enum_keeps_only_values_that_are_valid_for_the_node():
    node = compile_schema({"type": "integer", "enum": [1, "a", 2.5, True, 1]})
    assert isinstance(node, Lit)
    assert node.values == (b"1",)


def test_a_schema_cannot_make_the_gateway_call_an_address(monkeypatch):
    calls = []
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: calls.append(a))
    schema = {
        "type": "array",
        "items": {"$ref": "http://127.0.0.1:1/internal"},
        "enum": [["a"], []],
    }
    with pytest.raises(SchemaError, match="cannot be resolved"):
        compile_schema(schema)
    assert is_valid(["a"], canonical_json(schema)) is False
    assert calls == []


def test_literals_keep_utf8_and_escape_lone_surrogates():
    assert compile_schema({"const": "\u00e9"}).values == ('"\u00e9"'.encode(),)
    assert compile_schema({"const": "\ud800"}).values == (b'"\\ud800"',)


def test_boolean_and_null_are_literals():
    assert compile_schema({"type": "boolean"}).values == (b"true", b"false")
    assert compile_schema({"type": "null"}).values == (b"null",)


@pytest.mark.parametrize(
    "schema",
    [
        "not a schema",
        {"type": "string", "pattern": "a"},
        {"type": "string", "format": "email"},
        {"type": "string", "maxLength": 3},
        {"type": "number", "minimum": 0},
        {"$ref": "#/$defs/x", "$defs": {"x": {"type": "string"}}},
        {"oneOf": [{"type": "string"}]},
        {"anyOf": [{"type": "string"}]},
        {"type": ["string", "null"]},
        {"description": "no type"},
        {"type": "object", "additionalProperties": True},
        {"type": "object", "additionalProperties": {"type": "string"}},
        {"type": "object", "properties": {"a": True}},
        {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["b"]},
        {"type": "array"},
        {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 1},
        {"type": "array", "items": {"type": "string"}, "minItems": -1},
        {"enum": []},
        {"type": "string", "enum": [1, 2]},
        {"enum": [float("nan")]},
    ],
)
def test_rejects_unsupported_or_unsatisfiable_schemas_with_a_clear_error(schema):
    with pytest.raises(SchemaError):
        compile_schema(schema)

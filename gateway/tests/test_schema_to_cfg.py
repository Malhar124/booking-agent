import pytest

from gateway.core.schema_canon import canonical_json, is_valid
from gateway.grammar.parser import advance_bytes, initial, is_accept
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


# What Pydantic 2 writes for a model with a nested model, a list of it, and optional fields.
PYDANTIC = {
    "$defs": {
        "Address": {
            "properties": {
                "city": {"title": "City", "type": "string"},
                "unit": {"anyOf": [{"type": "integer"}, {"type": "null"}], "default": None},
            },
            "required": ["city"],
            "title": "Address",
            "type": "object",
        }
    },
    "properties": {
        "home": {"$ref": "#/$defs/Address"},
        "others": {"items": {"$ref": "#/$defs/Address"}, "type": "array"},
        "work": {"anyOf": [{"$ref": "#/$defs/Address"}, {"type": "null"}]},
    },
    "required": ["home", "others", "work"],
    "title": "Person",
    "type": "object",
}


def accepts(node, text):
    state = advance_bytes(initial(node), text.encode())
    return state is not None and is_accept(state)


def test_a_pydantic_schema_with_a_nested_model_and_optional_fields_compiles():
    node = compile_schema(PYDANTIC)
    assert node.shortest == b'{"home":{"city":""},"others":[],"work":null}'
    assert accepts(
        node, '{"home":{"city":"A","unit":7},"others":[{"city":"B","unit":null}],"work":null}'
    )
    assert accepts(node, '{"home":{"city":"A"},"others":[],"work":{"city":"C"}}')
    assert not accepts(node, '{"home":null,"others":[],"work":null}')


def test_a_list_of_types_accepts_each_of_them():
    node = compile_schema({"type": ["string", "integer", "number", "null"]})
    assert all(accepts(node, v) for v in ('"a"', "1", "-1.5", "null"))
    assert not any(accepts(node, v) for v in ("true", "[]", "{}", ""))
    node = compile_schema({"type": ["array", "null"], "items": {"type": "boolean"}})
    assert accepts(node, "[true]") and accepts(node, "null") and not accepts(node, "[null]")


def test_a_reference_is_a_json_pointer_into_the_schema():
    names = {"a/b": {"type": "null"}, "c~d": {"type": "boolean"}, "e f": {"type": "integer"}}
    refs = ["#/definitions/a~1b", "#/definitions/c~0d", "#/definitions/e%20f", "#/properties/p0"]
    props = {f"p{i}": {"$ref": r, "description": "ok"} for i, r in enumerate(refs)}
    schema = {"definitions": names, "type": "object", "properties": props, "required": list(props)}
    assert compile_schema(schema).shortest == b'{"p0":null,"p1":true,"p2":0,"p3":null}'
    root = {"$ref": "#/definitions/T", "definitions": {"T": {"type": "null"}}}
    assert compile_schema(root).shortest == b"null"


def test_definitions_that_grow_with_each_level_are_refused_fast():
    defs = {"d0": {"type": "string"}}
    for n in range(1, 60):  # 2**60 strings
        two = {k: {"$ref": f"#/$defs/d{n - 1}"} for k in "ab"}
        defs[f"d{n}"] = {"type": "object", "properties": two, "required": ["a", "b"]}
    with pytest.raises(SchemaError, match="over 4096 bytes"):
        compile_schema({"$ref": "#/$defs/d59", "$defs": defs})
    for d in defs.values():
        d.pop("required", None)
    assert compile_schema({"$ref": "#/$defs/d59", "$defs": defs}).shortest == b"{}"


@pytest.mark.parametrize(
    ("schema", "reason"),
    [
        ({"$ref": "#/$defs/x", "$defs": {"x": {"$ref": "#/$defs/x"}}}, "recursive"),
        (
            {
                "$ref": "#/$defs/tree",
                "$defs": {
                    "tree": {
                        "type": "object",
                        "properties": {
                            "kids": {"type": "array", "items": {"$ref": "#/$defs/tree"}}
                        },
                    }
                },
            },
            "recursive",
        ),
        ({"$ref": "#"}, "only '#/...'"),
        ({"$ref": "http://example.com/x.json"}, "only '#/...'"),
        ({"$ref": "#/$defs/nope"}, "points to nothing"),
        ({"$ref": "#/required/0", "type": "object", "required": ["a"]}, "with '\\$ref'"),
        ({"$ref": "#/examples/0", "examples": [{"type": "array", "minItems": "x"}]}, "invalid"),
        ({"$ref": "#/$defs/x", "$defs": {"x": {"type": "string"}}, "maxLength": 3}, "unsupported"),
        ({"anyOf": [{"type": "string"}, {"enum": ["a"]}]}, "start the same"),
        ({"oneOf": [{"type": "number"}, {"type": "integer"}]}, "start the same"),
        ({"anyOf": [{"type": "null"}], "type": "null"}, "with 'anyOf'"),
        (
            {
                "properties": {"a": {"$id": "http://example.com/a", "$ref": "#/$defs/x"}},
                "type": "object",
                "$defs": {"x": {"type": "string"}},
            },
            "'\\$id' inside",
        ),
    ],
)
def test_says_why_a_reference_or_a_choice_is_refused(schema, reason):
    with pytest.raises(SchemaError, match=reason):
        compile_schema(schema)


@pytest.mark.parametrize(
    "schema",
    [
        "not a schema",
        {"type": "string", "pattern": "a"},
        {"type": "string", "format": "email"},
        {"type": "string", "maxLength": 3},
        {"type": "number", "minimum": 0},
        {"allOf": [{"type": "string"}]},
        {"$schema": "http://json-schema.org/draft-03/schema#", "type": [{"type": "string"}]},
        {"$schema": "http://json-schema.org/draft-03/schema#", "type": "object", "required": True},
        {"anyOf": [{"type": "string"}, {"type": "string", "pattern": "a"}]},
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

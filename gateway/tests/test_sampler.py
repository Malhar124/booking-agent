import json

import jsonschema
import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from gateway.grammar.masker import Masker
from gateway.grammar.sampler import generate, sample
from gateway.grammar.schema_to_cfg import compile_schema
from gateway.grammar.token_trie import TokenTrie
from gateway.tests.strategies import EOS, LOGITS_SIZE, SCHEMAS, TOKENS

MASKER = Masker(TokenTrie(TOKENS, eos_ids=[EOS]))


def random_logits(seed: int):
    rng = np.random.default_rng(seed)
    return lambda _token: rng.normal(scale=3.0, size=LOGITS_SIZE)


def run(schema, next_logits, max_tokens, **kw) -> tuple[bytes, int]:
    events = list(generate(next_logits, compile_schema(schema), MASKER, max_tokens, **kw))
    return b"".join(e.data for e in events), len(events)


@pytest.mark.parametrize(("temperature", "top_p"), [(0.0, 1.0), (1.0, 1.0), (1.0, 0.5)])
def test_sample_never_picks_a_masked_token(temperature, top_p):
    rng = np.random.default_rng(0)
    logits = np.array([100.0, 1.0, 0.5, 0.0, 99.0])
    mask = np.array([False, True, True, False, False])
    picks = {sample(logits, mask, temperature, top_p, rng) for _ in range(200)}
    assert picks <= {1, 2}


def test_top_p_keeps_only_the_nucleus():
    rng = np.random.default_rng(0)
    logits = np.array([10.0, 9.0, 0.0])
    picks = {sample(logits, np.ones(3, bool), 1.0, 0.5, rng) for _ in range(200)}
    assert picks == {0}


@settings(max_examples=500, deadline=None)
@given(schema=SCHEMAS, seed=st.integers(0, 2**32 - 1), temperature=st.sampled_from([0.0, 1.0]))
def test_constrained_generation_is_always_schema_valid(schema, seed, temperature):
    budget = len(compile_schema(schema).shortest) + 40
    out, n = run(
        schema,
        random_logits(seed),
        budget,
        temperature=temperature,
        top_p=0.9,
        rng=np.random.default_rng(seed),
    )
    assert n <= budget
    jsonschema.validate(json.loads(out.decode("utf-8")), schema)


def test_budget_forces_the_shortest_completion_when_the_model_loops_in_a_string():
    schema = {"type": "object", "properties": {"s": {"type": "string"}}, "required": ["s"]}
    loop_on_a = np.full(LOGITS_SIZE, -10.0)
    loop_on_a[TOKENS.index(b"abc")] = 10.0
    out, n = run(schema, lambda _t: loop_on_a, max_tokens=12)
    assert n <= 12
    assert json.loads(out)["s"].startswith("abc")


def test_budget_below_the_shortest_output_is_an_error():
    with pytest.raises(ValueError, match="max_tokens"):
        run({"type": "array", "items": {"type": "null"}, "minItems": 5}, random_logits(0), 10)

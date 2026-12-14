import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from gateway.grammar.masker import Masker
from gateway.grammar.parser import advance_bytes, initial, is_accept
from gateway.grammar.schema_to_cfg import compile_schema
from gateway.grammar.token_trie import TokenTrie, hf_token_bytes
from gateway.tests.strategies import CONTROL, EOS, SCHEMAS, TOKENS


def brute_force(state) -> set[int]:
    allowed = {
        i
        for i, data in enumerate(TOKENS)
        if data and i != EOS and advance_bytes(state, data) is not None
    }
    return allowed | {EOS} if is_accept(state) else allowed


@settings(max_examples=200, deadline=None)
@given(schema=SCHEMAS, seed=st.integers(0, 2**32 - 1))
def test_mask_allows_a_token_if_and_only_if_the_parser_accepts_all_its_bytes(schema, seed):
    rng = np.random.default_rng(seed)
    masker = Masker(TokenTrie(TOKENS, eos_ids=[EOS]))
    state = initial(compile_schema(schema))
    for _ in range(30):
        mask, count = masker.mask(state)
        expected = brute_force(state)
        assert set(np.flatnonzero(mask)) == expected
        assert count == len(expected)
        assert not mask[CONTROL]
        choices = sorted(expected - {EOS})
        if not choices:
            break
        state = advance_bytes(state, TOKENS[int(rng.choice(choices))])


def test_cached_masks_are_read_only():
    masker = Masker(TokenTrie(TOKENS, eos_ids=[EOS]))
    mask, _ = masker.mask(initial(compile_schema({"type": "string"})))
    with pytest.raises(ValueError):
        mask[0] = True


def test_trie_requires_every_single_byte_token():
    with pytest.raises(ValueError, match="single-byte"):
        TokenTrie([b"a", b"b"], eos_ids=[])


def test_encode_uses_longest_tokens():
    trie = TokenTrie(TOKENS, eos_ids=[EOS])
    ids = trie.encode(b'"},"x')
    assert [TOKENS[i] for i in ids] == [b'"},', b'"', b"x"]


class FakeByteLevelTokenizer:
    tokens = ["Ġthe", "Ċ", "a", "<|im_end|>"]  # " the", "\n", "a", special
    all_special_ids = [3]
    added_tokens_decoder = {3: object()}

    def __len__(self):
        return len(self.tokens)

    def convert_ids_to_tokens(self, i):
        return self.tokens[i]


def test_hf_token_bytes_maps_byte_level_symbols_to_raw_bytes():
    assert hf_token_bytes(FakeByteLevelTokenizer()) == [b" the", b"\n", b"a", None]

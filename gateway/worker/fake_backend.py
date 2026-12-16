"""Model-free backend for CI: the real grammar engine with random logits seeded by the prompt."""

from __future__ import annotations

import json
import zlib
from typing import Any

import numpy as np

from gateway.grammar.masker import Masker
from gateway.grammar.sampler import LogitsFn
from gateway.grammar.token_trie import TokenTrie

_TOKENS: list[bytes | None] = [bytes([b]) for b in range(256)]
_TOKENS += [b'{"', b'":', b'",', b'"}', b'":"', b"true", b"false", b"null", b"the", None]


class FakeBackend:
    def __init__(self) -> None:
        self.masker = Masker(TokenTrie(_TOKENS, eos_ids=[len(_TOKENS) - 1]))
        # Favor letters, spaces and quotes so outputs stay short and readable.
        self._bias = np.array(
            [2.0 if t and t.isalpha() or t in (b" ", b'"') else 0.0 for t in _TOKENS]
        )

    def logits_fn(self, messages: list[dict[str, str]]) -> LogitsFn:
        rng = np.random.default_rng(zlib.crc32(json.dumps(messages).encode()))

        def step(_token: int | None) -> np.ndarray[Any, Any]:
            logits: np.ndarray[Any, Any] = rng.normal(size=len(_TOKENS)) + self._bias
            return logits

        return step

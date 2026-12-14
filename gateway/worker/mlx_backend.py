"""MLX inference backend. Only this module imports mlx, so Linux CI never loads it."""

from __future__ import annotations

import time
from typing import Any

import mlx.core as mx
import numpy as np
from mlx_lm import load
from mlx_lm.models.cache import make_prompt_cache

from gateway.grammar.masker import Masker
from gateway.grammar.sampler import LogitsFn
from gateway.grammar.token_trie import TokenTrie, hf_token_bytes


class MLXBackend:
    def __init__(self, model_name: str) -> None:
        self.model, self.tokenizer = load(model_name)
        t0 = time.perf_counter()
        token_bytes = hf_token_bytes(self.tokenizer)
        self.masker = Masker(TokenTrie(token_bytes, eos_ids=self.tokenizer.eos_token_ids))
        self.trie_build_s = time.perf_counter() - t0

    def logits_fn(self, messages: list[dict[str, str]]) -> LogitsFn:
        """A fresh KV cache per request; see gateway.grammar.sampler.LogitsFn."""
        # tokenize=False keeps the return type stable across transformers versions.
        text = self.tokenizer.apply_chat_template(
            messages, add_generation_prompt=True, tokenize=False
        )
        prompt = self.tokenizer.encode(text, add_special_tokens=False)
        cache = make_prompt_cache(self.model)

        def step(token: int | None) -> np.ndarray[Any, Any]:
            ids = mx.array(prompt if token is None else [token])
            logits = self.model(ids[None], cache=cache)[0, -1]
            return np.array(logits.astype(mx.float32))

        return step

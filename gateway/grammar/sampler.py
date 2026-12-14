"""Masked sampling and the constrained generation loop."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from gateway.grammar.masker import Mask, Masker
from gateway.grammar.parser import advance_bytes, initial, is_accept, shortest_completion
from gateway.grammar.schema_to_cfg import Node

# next_logits(None) runs the prompt; next_logits(token) feeds that token. Both return logits.
LogitsFn = Callable[[int | None], NDArray[Any]]


@dataclass(frozen=True, slots=True)
class TokenEvent:
    token_id: int
    data: bytes
    allowed: int  # tokens the mask allowed at this step
    mask_ms: float  # 0 for tokens forced by the budget guard


def sample(
    logits: NDArray[Any], mask: Mask, temperature: float, top_p: float, rng: np.random.Generator
) -> int:
    """Set masked logits to -inf, then apply temperature and top-p, and sample."""
    if not mask.any():
        raise ValueError("mask allows no token")
    # Models can pad logits past the tokenizer size; those ids are never valid.
    x = np.where(mask, logits[: mask.size].astype(np.float64), -np.inf)
    if temperature <= 0:
        return int(np.argmax(x))
    p = np.exp((x - x.max()) / temperature)
    p /= p.sum()
    if top_p < 1.0:
        order = np.argsort(-p, kind="stable")
        keep = order[: int(np.searchsorted(np.cumsum(p[order]), top_p)) + 1]
        nucleus = np.zeros_like(p)
        nucleus[keep] = p[keep]
        p = nucleus / nucleus.sum()
    return int(rng.choice(p.size, p=p))


def generate(
    next_logits: LogitsFn,
    grammar: Node,
    masker: Masker,
    max_tokens: int,
    temperature: float = 0.0,
    top_p: float = 1.0,
    rng: np.random.Generator | None = None,
) -> Iterator[TokenEvent]:
    """Yield tokens whose bytes always form a document valid for the grammar.

    Budget guard: no token may leave fewer tokens than the shortest completion needs
    (each byte is one token at most). When the budget is used up, the loop emits the
    shortest completion, so a model that loops in a long string still ends valid.
    """
    if len(grammar.shortest) > max_tokens:
        raise ValueError(
            f"max_tokens={max_tokens} is below the shortest valid output "
            f"({len(grammar.shortest)} tokens)"
        )
    trie, rng = masker.trie, rng or np.random.default_rng()
    eos = set(trie.eos_ids)
    state, pending, remaining = initial(grammar), None, max_tokens
    while remaining > 0:
        t0 = time.perf_counter()
        mask, allowed = masker.mask(state)
        mask_ms = (time.perf_counter() - t0) * 1000
        if is_accept(state) and allowed == len(eos):
            return  # only EOS is left: stop without another model call
        completion = shortest_completion(state)
        if len(completion) >= remaining:
            for tok in trie.encode(completion):
                yield TokenEvent(tok, _bytes(trie.token_bytes[tok]), 1, 0.0)
            return
        logits = next_logits(pending)
        candidates = mask
        while True:
            tok = sample(logits, candidates, temperature, top_p, rng)
            if tok in eos:
                return
            data = _bytes(trie.token_bytes[tok])
            nxt = advance_bytes(state, data)
            assert nxt is not None, "mask allowed a token the parser rejects"
            if len(shortest_completion(nxt)) < remaining:
                break
            if candidates is mask:
                candidates = mask.copy()
            candidates[tok] = False  # would overrun the budget; resample
        state, pending, remaining = nxt, tok, remaining - 1
        yield TokenEvent(tok, data, allowed, mask_ms)


def _bytes(data: bytes | None) -> bytes:
    assert data is not None, "control tokens are never allowed"
    return data

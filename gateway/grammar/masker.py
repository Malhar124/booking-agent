"""Allowed-token masks: walk the token trie and the parser state together."""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

from gateway.grammar.parser import S_TEXT, State, advance, is_accept
from gateway.grammar.token_trie import TokenTrie, TrieNode

Mask = NDArray[np.bool_]


class Masker:
    def __init__(self, trie: TokenTrie, max_cache: int = 256) -> None:
        self.trie = trie
        self.max_cache = max_cache
        self._cache: dict[State, tuple[Mask, int]] = {}

    def mask(self, state: State) -> tuple[Mask, int]:
        """Boolean mask over the vocabulary and the number of allowed tokens.

        A token is allowed only if the parser accepts all its bytes. EOS is allowed only
        in an accept state. Control tokens are never in the trie, so never allowed.
        Masks are cached per state: states repeat often (for example inside a string).
        """
        hit = self._cache.get(state)
        if hit is not None:
            return hit
        trie = self.trie
        if state and state[-1] == S_TEXT:
            root, mask = trie.text_root, trie.plain.copy()
        else:
            root, mask = trie.root, np.zeros(len(trie.token_bytes), dtype=bool)
        ids: list[int] = []
        walk: list[tuple[TrieNode, State]] = [(root, state)]
        while walk:
            node, st = walk.pop()
            for b, child in node.children.items():
                nxt = advance(st, b)
                if nxt is None:
                    continue  # prunes the whole subtree
                ids.extend(child.ids)
                if child.children:
                    walk.append((child, nxt))
        if is_accept(state):
            ids.extend(trie.eos_ids)
        mask[ids] = True
        mask.flags.writeable = False  # shared through the cache
        count = int(mask.sum())
        if len(self._cache) >= self.max_cache:
            self._cache.clear()  # shortcut: drop all instead of LRU; fine for few schemas
        self._cache[state] = (mask, count)
        return mask, count

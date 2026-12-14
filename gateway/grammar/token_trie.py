"""Trie of vocabulary tokens as raw bytes. Built one time at worker startup."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import Any

import numpy as np


class TrieNode:
    __slots__ = ("children", "ids")

    def __init__(self) -> None:
        self.children: dict[int, TrieNode] = {}
        self.ids: list[int] = []  # tokens whose bytes end at this node


class TokenTrie:
    def __init__(self, token_bytes: Sequence[bytes | None], eos_ids: Collection[int]) -> None:
        """token_bytes[i] is the raw bytes of token i, or None for a control token."""
        self.token_bytes = token_bytes
        self.eos_ids = tuple(sorted(set(eos_ids)))
        self.root = TrieNode()
        # Inside a JSON string, plain-text tokens are always valid and keep the parser state.
        # The masker takes them as one precomputed set and walks text_root for the rest.
        self.plain = np.zeros(len(token_bytes), dtype=bool)
        self.text_root = TrieNode()
        for i, data in enumerate(token_bytes):
            if not data or i in self.eos_ids:
                continue
            _insert(self.root, data, i)
            if _is_plain_text(data):
                self.plain[i] = True
            else:
                _insert(self.text_root, data, i)
        # Single bytes guarantee that any valid continuation can be spelled (budget guard).
        if any(not (c := self.root.children.get(b)) or not c.ids for b in range(256)):
            raise ValueError("vocabulary must have all 256 single-byte tokens (byte-level BPE)")

    def encode(self, data: bytes) -> list[int]:
        """Greedy longest-match tokenization. Used to force a completion."""
        out: list[int] = []
        i = 0
        while i < len(data):
            node, best, end = self.root, -1, i
            for j in range(i, len(data)):
                child = node.children.get(data[j])
                if child is None:
                    break
                node = child
                if node.ids:
                    best, end = node.ids[0], j + 1
            out.append(best)
            i = end
        return out


def _insert(root: TrieNode, data: bytes, token_id: int) -> None:
    node = root
    for b in data:
        node = node.children.setdefault(b, TrieNode())
    node.ids.append(token_id)


def _is_plain_text(data: bytes) -> bool:
    """Complete UTF-8 with no quote, backslash or control character."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return not any(c in '"\\' or c < " " for c in text)


def _byte_decoder() -> dict[str, int]:
    """Inverse of the GPT-2 bytes_to_unicode table used by byte-level BPE vocabularies."""
    bs = [*range(0x21, 0x7F), *range(0xA1, 0xAD), *range(0xAE, 0x100)]
    cs = list(bs)
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return {chr(c): b for b, c in zip(bs, cs, strict=True)}


def hf_token_bytes(tokenizer: Any) -> list[bytes | None]:
    """Raw bytes for each token of a byte-level BPE tokenizer; None for special tokens."""
    decode = _byte_decoder()
    special = set(tokenizer.all_special_ids) | set(getattr(tokenizer, "added_tokens_decoder", {}))
    out: list[bytes | None] = []
    for i in range(len(tokenizer)):
        token = None if i in special else tokenizer.convert_ids_to_tokens(i)
        if token is None:
            out.append(None)
            continue
        try:
            out.append(bytes(decode[ch] for ch in token))
        except KeyError as e:
            raise ValueError(f"token {i} ({token!r}) is not byte-level BPE") from e
    return out

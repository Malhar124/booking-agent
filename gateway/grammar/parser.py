"""Incremental pushdown parser over bytes for a compiled grammar.

A state is an immutable tuple of frames, one per open value. advance() returns a new
state, or None when the byte is invalid, and never changes the old state. So a copy is
free: the masker walks the token trie from one state without cloning it.
"""

from __future__ import annotations

from typing import Any

from gateway.grammar.schema_to_cfg import Alt, Arr, Lit, Node, Num, Obj, Str

Frame = tuple[Any, ...]
State = tuple[Frame, ...]

STR, NUM, LIT, ARR, OBJ, ALT, _PUSH = range(7)
# One space may follow ':' and ',', as json.dumps writes it. With no space allowed, a model that
# wants to write ` [{"` takes the best token that is left, and that can be `[]` (ADR-014).
SPACE = 0x20
_DONE: Frame = ("done",)  # the frame consumed the byte and is complete
_PASS: Frame = ("pass",)  # the frame is complete; the byte belongs to the parent

# shortcut: no exponent and at most 15 digits in each number part. This keeps floats
# finite (Python reads "1e999" as inf). Add exponents if a schema needs them.
MAX_DIGITS = 15

# String frame: (STR, st, lo, hi). st: -1 before the opening quote, 0 in text,
# 1 after '\', 2 after '\u', 3 after '\uD' (next hex must be 0-7: no surrogates),
# 11..13 hex digits left, 21..23 UTF-8 continuation bytes left (next one in lo..hi).
S_TEXT: Frame = (STR, 0, 0, 0)
_UTF8_LEAD: dict[int, Frame] = {b: (STR, 21, 0x80, 0xBF) for b in range(0xC2, 0xE0)}
_UTF8_LEAD.update({b: (STR, 22, 0x80, 0xBF) for b in range(0xE1, 0xF0)})
_UTF8_LEAD.update({b: (STR, 23, 0x80, 0xBF) for b in range(0xF1, 0xF4)})
_UTF8_LEAD.update(
    {
        0xE0: (STR, 22, 0xA0, 0xBF),
        0xED: (STR, 22, 0x80, 0x9F),  # no overlong, no surrogates
        0xF0: (STR, 23, 0x90, 0xBF),
        0xF4: (STR, 23, 0x80, 0x8F),
    }  # no overlong, <= U+10FFFF
)
_HEX = frozenset(b"0123456789abcdefABCDEF")
_ESCAPES = frozenset(b'"\\/bfnrt')


def initial(node: Node) -> State:
    return (_start(node),)


def _start(node: Node) -> Frame:
    if isinstance(node, Str):
        return (STR, -1, 0, 0)
    if isinstance(node, Num):
        return (NUM, node.integer, 0, 0)
    if isinstance(node, Lit):
        return (LIT, node.values, 0)
    if isinstance(node, Arr):
        return (ARR, node, 0, -1)
    if isinstance(node, Alt):
        return (ALT, node)
    return (OBJ, node, 0, -1, (), 0)


def _str(f: Frame, b: int) -> Frame | None:
    st = f[1]
    if st == 0:
        if b == 0x22:
            return _DONE
        if b == 0x5C:
            return (STR, 1, 0, 0)
        if 0x20 <= b < 0x80:
            return f
        return _UTF8_LEAD.get(b)  # None for control bytes and invalid lead bytes
    if st > 20:
        if not f[2] <= b <= f[3]:
            return None
        return S_TEXT if st == 21 else (STR, st - 1, 0x80, 0xBF)
    if st == -1:
        return S_TEXT if b == 0x22 else None
    if st == 1:
        if b in _ESCAPES:
            return S_TEXT
        return (STR, 2, 0, 0) if b == 0x75 else None
    if b not in _HEX:
        return None
    if st == 2:
        return (STR, 3, 0, 0) if b in (0x44, 0x64) else (STR, 13, 0, 0)
    if st == 3:
        return (STR, 12, 0, 0) if b <= 0x37 else None
    return S_TEXT if st == 11 else (STR, st - 1, 0, 0)


# Number frame: (NUM, integer, st, digits). st: 0 start, 1 after '-', 2 after a leading
# '0', 3 in integer digits, 4 after '.', 5 in fraction digits. 2, 3 and 5 are complete.
def _num(f: Frame, b: int) -> Frame | None:
    _, integer, st, n = f
    digit = 0x30 <= b <= 0x39
    if st == 0 and b == 0x2D:
        return (NUM, integer, 1, 0)
    if st <= 1:
        if b == 0x30:
            return (NUM, integer, 2, 0)
        return (NUM, integer, 3, 1) if digit else None
    if st == 4:
        return (NUM, integer, 5, 1) if digit else None
    if digit and st != 2 and n < MAX_DIGITS:
        return (NUM, integer, st, n + 1)
    if b == 0x2E and st != 5 and not integer:
        return (NUM, integer, 4, 0)
    return _PASS


# Literal frame: (LIT, candidates, pos). Candidates all match the bytes seen so far.
def _lit(f: Frame, b: int) -> Frame | None:
    cands, pos = f[1], f[2]
    nxt = tuple(c for c in cands if len(c) > pos and c[pos] == b)
    if nxt:
        if len(nxt) == 1 and len(nxt[0]) == pos + 1:
            return _DONE
        return (LIT, nxt, pos + 1)
    return _PASS if any(len(c) == pos for c in cands) else None


# Array frame: (ARR, node, count, st). st: -1 before '[', 0 after '[', 1 after an item,
# 2 after ',' (or while an item is open above this frame), 3 after ', '.
def _arr(f: Frame, b: int) -> Frame | None:
    _, node, count, st = f
    if st == -1:
        return (ARR, node, 0, 0) if b == 0x5B else None
    if st == 1:
        if b == 0x2C:
            ok = node.max_items is None or count < node.max_items
            return (ARR, node, count, 2) if ok else None
        return _DONE if b == 0x5D and count >= node.min_items else None
    if st == 0 and b == 0x5D:
        return _DONE if node.min_items == 0 else None
    if st == 0 and node.max_items == 0:
        return None
    if st == 2 and b == SPACE:
        return (ARR, node, count, 3)
    return (_PUSH, (ARR, node, count, 2), _start(node.item))


# Object frame: (OBJ, node, idx, st, cands, pos). idx: first property not yet used.
# st: -1 before '{', 0 after '{', 1 in a key (cands match key bytes [:pos]),
# 2 after ':' (or while the value is open above this frame), 3 after a value, 4 after ','.
# In 2 and 4, pos is 1 when the one space is written.
def _obj(f: Frame, b: int) -> Frame | None:
    _, node, idx, st, cands, pos = f
    if st == 1:
        keys = node.keys
        nxt = tuple(i for i in cands if keys[i][pos] == b)  # prefix-free: pos < len(key)
        if not nxt:
            return None
        if len(nxt) == 1 and len(keys[nxt[0]]) == pos + 1:
            return (OBJ, node, nxt[0] + 1, 2, (), 0)
        return (OBJ, node, idx, 1, nxt, pos + 1)
    if st in (2, 4) and b == SPACE and not pos:
        return (OBJ, node, idx, st, (), 1)
    if st == 2:
        return (_PUSH, f, _start(node.children[idx - 1]))
    if st == 3:
        if b == 0x2C:
            return (OBJ, node, idx, 4, (), 0) if idx < len(node.keys) else None
        return _DONE if b == 0x7D and node.can_close[idx] else None
    if st == -1:
        return (OBJ, node, 0, 0, (), 0) if b == 0x7B else None
    if b == 0x22 and node.cand_at[idx]:
        return (OBJ, node, idx, 1, node.cand_at[idx], 1)
    return _DONE if b == 0x7D and st == 0 and node.can_close[idx] else None


# Choice frame: (ALT, node), before the first byte. That byte picks the node, so the frame of the
# picked node takes its place.
def _alt(f: Frame, b: int) -> Frame | None:
    node = f[1].by_byte.get(b)
    if node is None:
        return None
    start = _start(node)
    return _STEP[start[0]](start, b)


_STEP = (_str, _num, _lit, _arr, _obj, _alt)


def _after_child(parent: Frame) -> Frame:
    if parent[0] == ARR:
        node = parent[1]
        return (ARR, node, min(parent[2] + 1, node.cap), 1)
    return (OBJ, parent[1], parent[2], 3, (), 0)


def _pop(state: State) -> State:
    rest = state[:-1]
    return rest[:-1] + (_after_child(rest[-1]),) if rest else rest


def advance(state: State, b: int) -> State | None:
    """Feed one byte. Returns the new state, or None if the byte cannot come next."""
    while state:
        f = state[-1]
        r = _STEP[f[0]](f, b)
        if r is None:
            return None
        if r is _DONE:
            return _pop(state)
        if r is _PASS:
            state = _pop(state)
            continue
        if r[0] == _PUSH:
            state = state[:-1] + (r[1], r[2])
            continue
        return state if r is f else state[:-1] + (r,)
    return None  # the document is complete: nothing can follow


def advance_bytes(state: State, data: bytes) -> State | None:
    for b in data:
        nxt = advance(state, b)
        if nxt is None:
            return None
        state = nxt
    return state


def is_accept(state: State) -> bool:
    """True when the bytes so far form a complete document."""
    if not state:
        return True
    if len(state) > 1:
        return False
    f = state[0]
    if f[0] == NUM:
        return bool(f[2] in (2, 3, 5))
    return f[0] == LIT and any(len(c) == f[2] for c in f[1])


def shortest_completion(state: State) -> bytes:
    """The shortest bytes that turn this state into a complete document."""
    if not state:
        return b""
    parts = [_finish(state[-1])]
    parts.extend(_finish(_after_child(f)) for f in reversed(state[:-1]))
    return b"".join(parts)


def _finish(f: Frame) -> bytes:
    tag = f[0]
    if tag == STR:
        st: int = f[1]
        if st > 20:
            return bytes([f[2]]) + b"\x80" * (st - 21) + b'"'
        if st > 10:
            return b"0" * (st - 10) + b'"'
        return {-1: b'""', 0: b'"', 1: b'n"', 2: b'0000"', 3: b'000"'}[st]
    if tag == NUM:
        return b"0" if f[2] in (0, 1, 4) else b""
    if tag == LIT:
        cands: tuple[bytes, ...] = f[1]
        return min(cands, key=len)[f[2] :]
    if tag == ARR:
        arr: Arr = f[1]
        count: int = f[2]
        if f[3] == -1:
            return arr.shortest
        if f[3] == 1:
            return b"".join([b"," + arr.item.shortest] * (arr.min_items - count)) + b"]"
        if f[3] == 0 and arr.min_items == 0:
            return b"]"
        return arr.item.shortest + _finish((ARR, arr, min(count + 1, arr.cap), 1))
    if tag == ALT:
        alt: Alt = f[1]
        return alt.shortest
    obj: Obj = f[1]
    idx: int = f[2]
    ost: int = f[3]
    if ost == -1:
        return obj.shortest
    if ost == 3:
        return obj.tail(idx)
    if ost == 2:
        return obj.suffix(idx - 1)
    if ost == 1:
        pos: int = f[5]
        keys: range | tuple[int, ...] = f[4]
        return min((obj.keys[i][pos:] + obj.suffix(i) for i in keys), key=len)
    if ost == 0 and obj.can_close[idx]:
        return b"}"
    return min((obj.keys[i] + obj.suffix(i) for i in obj.cand_at[idx]), key=len)

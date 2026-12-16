"""Semantic cache (spec 8.4): one flat inner-product index per schema hash, entries in SQLite.

One index per schema gives schema isolation by design (FR3). A hit needs similarity at or
above the schema's threshold, an unexpired entry and an output that still validates.
"""

from __future__ import annotations

import asyncio
import json
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import aiosqlite
import numpy as np
from numpy.typing import NDArray

from gateway.core.schema_canon import is_valid, sha256
from gateway.db import queries
from gateway.db.connection import now_iso

Vector = NDArray[np.float32]


class Embedder(Protocol):
    @property
    def dim(self) -> int: ...

    def encode(self, text: str) -> Vector: ...


@dataclass(frozen=True)
class Hit:
    id: int
    output: Any
    similarity: float


class FlatIndex:
    """Exact inner-product search over (id, vector) rows, the same math as faiss IndexFlatIP.

    numpy, not faiss-cpu: the faiss wheel bundles a second OpenMP runtime next to torch's,
    and the two abort or segfault the process on macOS (see README, spec deviations).
    """

    def __init__(self, dim: int) -> None:
        self.ids: NDArray[np.int64] = np.empty(0, dtype=np.int64)
        self.vecs: Vector = np.empty((0, dim), dtype=np.float32)

    def add(self, ids: NDArray[np.int64], vecs: Vector) -> None:
        # shortcut: each add copies the matrix (O(n)); fine for one user, use a growable
        # buffer if a schema passes ~100k entries.
        self.ids = np.concatenate([self.ids, ids])
        self.vecs = np.concatenate([self.vecs, vecs])

    def remove(self, entry_id: int) -> None:
        keep = self.ids != entry_id
        self.ids, self.vecs = self.ids[keep], self.vecs[keep]

    def search(self, vec: Vector, k: int) -> list[tuple[float, int]]:
        """The k best (similarity, id) pairs, best first."""
        sims = self.vecs @ vec
        top = np.argsort(-sims, kind="stable")[:k]
        return [(float(sims[i]), int(self.ids[i])) for i in top]


class SemanticCache:
    def __init__(
        self,
        db: aiosqlite.Connection,
        embedder: Embedder,
        index_dir: Path,
        default_threshold: float,
        ttl_hours: float,
    ) -> None:
        self.db, self.embedder, self.index_dir = db, embedder, index_dir
        self.default_threshold, self.ttl_s = default_threshold, ttl_hours * 3600
        self.indexes: dict[str, FlatIndex] = {}
        self.writing = asyncio.Lock()

    async def embed(self, text: str) -> Vector:
        return await asyncio.to_thread(self.embedder.encode, text)

    async def load(self) -> None:
        await self._purge()
        for schema_hash in await queries.semantic_schemas(self.db):
            await self._index(schema_hash)

    async def _index(self, schema_hash: str) -> FlatIndex:
        """The index of a semantic schema: from memory, from its file, or from the prompts when
        the file does not match the database (after a crash). Exact mode has no index."""
        async with self.writing:  # an entry that is stored during the build would be missing
            if schema_hash in self.indexes:
                return self.indexes[schema_hash]
            rows = await queries.cache_prompts(self.db, schema_hash)
            ids = np.array([entry_id for entry_id, _ in rows], dtype=np.int64)
            index = self._read(self.index_dir / f"{schema_hash}.npz")
            if index is None or not np.array_equal(np.sort(index.ids), ids):
                index = FlatIndex(self.embedder.dim)
                if rows:
                    index.add(ids, np.stack([await self.embed(prompt) for _, prompt in rows]))
            self.indexes[schema_hash] = index
            return index

    async def _purge(self) -> None:
        """Deletes the expired entries. They can never be a hit, and they hold the user's words."""
        for entry_id, schema_hash in await queries.delete_expired(self.db):
            if schema_hash in self.indexes:
                self.indexes[schema_hash].remove(entry_id)

    def save(self) -> None:
        self.index_dir.mkdir(parents=True, exist_ok=True)
        for schema_hash, index in self.indexes.items():
            np.savez(self.index_dir / f"{schema_hash}.npz", ids=index.ids, vecs=index.vecs)

    async def lookup(
        self, schema_hash: str, prompt: str, canonical: str
    ) -> tuple[Hit | None, Vector | None]:
        """Returns the best valid hit (or None) and the prompt vector, if one was computed."""
        threshold = await queries.schema_threshold(self.db, schema_hash, self.default_threshold)
        vec: Vector | None = None
        if threshold >= 1.0:
            # Exact mode: the same prompt text, found by one query with no embedding. Different
            # prompts can share a vector (bge truncates at 512 tokens), and in the H3 sweep no
            # lower threshold kept false hits under 1% (bench/results/cache_summary.json).
            ids = await queries.cache_ids_by_prompt(self.db, schema_hash, sha256(prompt), prompt)
            candidates = [(1.0, entry_id) for entry_id in ids]
        else:
            vec = await self.embed(prompt)
            found = (await self._index(schema_hash)).search(vec, 4)
            candidates = [(sim, i) for sim, i in found if sim >= threshold - 1e-6]  # float noise
        now = now_iso()
        for sim, entry_id in candidates:
            row = await queries.cache_entry(self.db, entry_id)
            output = json.loads(row["output_json"]) if row else None
            if row is None or row["expires_at"] <= now or not is_valid(output, canonical):
                await self.delete(entry_id, schema_hash)  # expired or invalid: drop it
                continue
            await queries.record_cache_hit(self.db, entry_id, sim)
            return Hit(entry_id, output, round(sim, 4)), vec
        return None, vec

    async def store(
        self, schema_hash: str, canonical: str, prompt: str, output: Any, vec: Vector | None
    ) -> None:
        """Callers store only validated outputs (FR7)."""
        async with self.writing:
            index = self.indexes.get(schema_hash)
            if index is not None and vec is None:
                vec = await self.embed(prompt)
            await self._purge()
            await queries.upsert_schema(self.db, schema_hash, canonical, self.default_threshold)
            entry_id = await queries.insert_cache_entry(
                self.db, schema_hash, prompt, sha256(prompt), json.dumps(output), self.ttl_s
            )
            if index is not None and vec is not None:
                index.add(np.array([entry_id], dtype=np.int64), vec[None, :])

    async def delete(self, entry_id: int, schema_hash: str | None = None) -> bool:
        if schema_hash is None:
            row = await queries.cache_entry(self.db, entry_id)
            if row is None:
                return False
            schema_hash = row["schema_hash"]
        await queries.delete_cache_entry(self.db, entry_id)
        index = self.indexes.get(schema_hash)
        if index is not None:
            index.remove(entry_id)
        return True

    async def clear(self) -> int:
        deleted = await queries.clear_cache(self.db)
        self.indexes.clear()
        for path in self.index_dir.glob("*.npz"):  # only our own index files
            path.unlink()
        return deleted

    def _read(self, path: Path) -> FlatIndex | None:
        try:
            with np.load(path, allow_pickle=False) as f:
                index = FlatIndex(self.embedder.dim)
                index.ids, index.vecs = f["ids"], f["vecs"]
        except (OSError, ValueError, KeyError, zipfile.BadZipFile):  # missing or damaged
            return None
        return index if index.vecs.shape[1:] == (self.embedder.dim,) else None

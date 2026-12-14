"""Semantic cache (spec 8.4): one FAISS index per schema hash, entries in SQLite.

One index per schema gives schema isolation by design (FR3). A hit needs similarity at or
above the schema's threshold, an unexpired entry and an output that still validates.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import aiosqlite
import faiss
import numpy as np
from numpy.typing import NDArray

from gateway.core.schema_canon import is_valid
from gateway.db import queries
from gateway.db.connection import now_iso

Vector = NDArray[np.float32]


class Embedder(Protocol):
    dim: int

    def encode(self, text: str) -> Vector: ...


@dataclass(frozen=True)
class Hit:
    id: int
    output: Any
    similarity: float


class SemanticCache:
    def __init__(
        self,
        db: aiosqlite.Connection,
        embedder: Embedder,
        faiss_dir: Path,
        default_threshold: float,
        ttl_hours: float,
    ) -> None:
        self.db, self.embedder, self.faiss_dir = db, embedder, faiss_dir
        self.default_threshold, self.ttl_s = default_threshold, ttl_hours * 3600
        self.indexes: dict[str, faiss.Index] = {}

    async def embed(self, text: str) -> Vector:
        return await asyncio.to_thread(self.embedder.encode, text)

    async def load(self) -> None:
        """Loads saved indexes. Rebuilds any that do not match the database (after a crash)."""
        for schema_hash, rows in (await queries.cache_prompts(self.db)).items():
            path = self.faiss_dir / f"{schema_hash}.index"
            index = faiss.read_index(str(path)) if path.exists() else None
            if index is None or index.ntotal != len(rows) or index.d != self.embedder.dim:
                index = self._new_index()
                vecs = np.stack([await self.embed(prompt) for _, prompt in rows])
                index.add_with_ids(vecs, np.array([i for i, _ in rows], dtype=np.int64))
            self.indexes[schema_hash] = index

    def save(self) -> None:
        self.faiss_dir.mkdir(parents=True, exist_ok=True)
        for schema_hash, index in self.indexes.items():
            faiss.write_index(index, str(self.faiss_dir / f"{schema_hash}.index"))

    async def lookup(
        self, schema_hash: str, prompt: str, canonical: str
    ) -> tuple[Hit | None, Vector]:
        """Returns the best valid hit (or None) and the prompt vector, reused by store()."""
        vec = await self.embed(prompt)
        index = self.indexes.get(schema_hash)
        if index is None or index.ntotal == 0:
            return None, vec
        threshold = await queries.schema_threshold(self.db, schema_hash, self.default_threshold)
        sims, ids = index.search(vec[None, :], min(4, index.ntotal))
        now = now_iso()
        for sim, entry_id in zip(sims[0].tolist(), ids[0].tolist(), strict=True):
            if entry_id < 0 or sim < threshold:
                break  # results come sorted by similarity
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
        if vec is None:
            vec = await self.embed(prompt)
        await queries.upsert_schema(self.db, schema_hash, canonical, self.default_threshold)
        entry_id = await queries.insert_cache_entry(
            self.db, schema_hash, prompt, json.dumps(output), self.ttl_s
        )
        index = self.indexes.setdefault(schema_hash, self._new_index())
        index.add_with_ids(vec[None, :], np.array([entry_id], dtype=np.int64))

    async def delete(self, entry_id: int, schema_hash: str | None = None) -> bool:
        if schema_hash is None:
            row = await queries.cache_entry(self.db, entry_id)
            if row is None:
                return False
            schema_hash = row["schema_hash"]
        await queries.delete_cache_entry(self.db, entry_id)
        index = self.indexes.get(schema_hash)
        if index is not None:
            index.remove_ids(faiss.IDSelectorBatch(np.array([entry_id], dtype=np.int64)))
        return True

    async def clear(self) -> int:
        deleted = await queries.clear_cache(self.db)
        self.indexes.clear()
        for path in self.faiss_dir.glob("*.index"):  # only our own index files
            path.unlink()
        return deleted

    def _new_index(self) -> faiss.Index:
        return faiss.IndexIDMap(faiss.IndexFlatIP(self.embedder.dim))

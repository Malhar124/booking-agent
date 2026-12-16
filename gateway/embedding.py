"""Prompt embedders. Vectors are L2-normalized, so inner product equals cosine similarity."""

from __future__ import annotations

import re
import zlib
from functools import cached_property
from typing import Any

import numpy as np
from numpy.typing import NDArray

from gateway.config import Settings
from gateway.core.cache import Embedder


class HashEmbedder:
    """Bag of words hashed into buckets. For tests and CI: no model download."""

    dim = 256

    def encode(self, text: str) -> NDArray[np.float32]:
        v = np.zeros(self.dim, dtype=np.float32)
        for word in re.findall(r"\w+", text.lower()):
            v[zlib.crc32(word.encode()) % self.dim] += 1.0
        norm = float(np.linalg.norm(v))
        return v / norm if norm else v


class STEmbedder:
    """sentence-transformers model (spec: bge-small-en-v1.5). Its first use loads it: it takes
    350 MB and at least 7 s, and the exact cache mode never needs it."""

    def __init__(self, model: str, device: str) -> None:
        self.name, self.device = model, device

    @cached_property
    def model(self) -> Any:
        from sentence_transformers import SentenceTransformer  # macOS-only dependency

        return SentenceTransformer(self.name, device=self.device)

    @cached_property
    def dim(self) -> int:
        return int(self.encode("dimension probe").shape[0])

    def encode(self, text: str) -> NDArray[np.float32]:
        return np.asarray(self.model.encode(text, normalize_embeddings=True), dtype=np.float32)


def make_embedder(settings: Settings) -> Embedder:
    if settings.embed_model == "fake":
        return HashEmbedder()
    return STEmbedder(settings.embed_model, settings.embed_device)

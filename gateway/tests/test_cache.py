import asyncio
import sqlite3
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from gateway.core.cache import SemanticCache
from gateway.db.connection import connect
from gateway.embedding import HashEmbedder
from gateway.tests.test_gateway import ORDER, PROMPT, make_client

SENTIMENT = {
    "type": "object",
    "properties": {"label": {"enum": ["pos", "neg"]}},
    "required": ["label"],
}


def gen(c, prompt=PROMPT, schema=ORDER, **options):
    body = {"prompt": prompt, "schema": schema, "options": options}
    return c.post("/v1/generate", json=body)


def test_repeated_prompt_is_answered_from_the_cache(tmp_path):
    with make_client(tmp_path) as c:
        first = gen(c).json()
        second = gen(c).json()
    assert first["path"] == "cloud"
    assert second["path"] == "cache" and second["similarity"] == 1.0
    assert second["output"] == first["output"]


@pytest.mark.parametrize("threshold", [1.0, 0.5])  # exact mode and semantic mode
def test_no_cross_schema_hits(tmp_path, threshold):
    with make_client(tmp_path, cache_default_threshold=threshold) as c:
        gen(c)
        assert gen(c, schema=SENTIMENT).json()["path"] == "cloud"


def test_changed_entity_is_a_miss(tmp_path):
    with make_client(tmp_path) as c:
        gen(c)
        assert gen(c, prompt=PROMPT.replace("Pune", "Delhi")).json()["path"] == "cloud"


def test_use_cache_false_neither_reads_nor_writes(tmp_path):
    with make_client(tmp_path) as c:
        gen(c, use_cache=False)
        assert gen(c).json()["path"] == "cloud"
        assert gen(c, use_cache=False).json()["path"] == "cloud"


def test_forced_cache_path_is_404_on_a_miss_and_a_hit_after_a_store(tmp_path):
    with make_client(tmp_path) as c:
        r = gen(c, force_path="cache")
        assert r.status_code == 404 and r.json()["detail"]["code"] == "cache_miss"
        gen(c)
        assert gen(c, force_path="cache").json()["path"] == "cache"


def test_expired_entries_are_not_returned(tmp_path):
    with make_client(tmp_path, cache_ttl_hours=0) as c:
        gen(c)
        assert gen(c).json()["path"] == "cloud"


def test_a_cached_output_that_fails_validation_is_dropped(tmp_path):
    with make_client(tmp_path) as c:
        gen(c)
        with sqlite3.connect(tmp_path / "t.db") as db:
            db.execute("UPDATE cache_entries SET output_json = '{\"item\": 1}'")
        assert gen(c).json()["path"] == "cloud"
        assert len(c.get("/v1/cache").json()[0]["entries"]) == 1  # the bad one is gone


def test_indexes_survive_a_restart_and_are_rebuilt_if_missing(tmp_path):
    with make_client(tmp_path, cache_default_threshold=0.9) as c:  # semantic mode uses the index
        gen(c)
    assert list((tmp_path / "index").glob("*.npz"))
    with make_client(tmp_path, cache_default_threshold=0.9) as c:
        assert gen(c).json()["path"] == "cache"
    for f in (tmp_path / "index").glob("*.npz"):
        f.unlink()
    with make_client(tmp_path, cache_default_threshold=0.9) as c:
        assert gen(c).json()["path"] == "cache"


def test_cache_endpoints_list_delete_and_clear(tmp_path):
    with make_client(tmp_path) as c:
        gen(c)
        gen(c, prompt="Classify: great product", schema=SENTIMENT)
        gen(c, prompt="Classify: bad product", schema=SENTIMENT)
        groups = {g["schema"]["required"][0]: g for g in c.get("/v1/cache").json()}
        assert len(groups["label"]["entries"]) == 2 and groups["item"]["threshold"] == 1.0
        entry = groups["item"]["entries"][0]
        assert c.delete(f"/v1/cache/{entry['id']}").status_code == 204
        assert c.delete(f"/v1/cache/{entry['id']}").status_code == 404
        assert gen(c).json()["path"] == "cloud"
        assert c.delete("/v1/cache").json() == {"deleted": 3}
        assert c.get("/v1/cache").json() == []


def test_flat_index_returns_best_matches_first_and_forgets_removed_ids():
    import numpy as np

    from gateway.core.cache import FlatIndex

    index = FlatIndex(3)
    index.add(np.array([10, 20, 30]), np.eye(3, dtype=np.float32))
    query = np.array([0.8, 0.6, 0.0], dtype=np.float32)
    assert [i for _, i in index.search(query, 3)] == [10, 20, 30]
    index.remove(10)
    assert index.search(query, 1) == [(np.float32(0.6).item(), 20)]


def test_default_exact_mode_rejects_a_different_prompt_with_an_identical_vector(tmp_path):
    # The hash embedder ignores word order, as bge ignores tokens past 512: same vector,
    # different question.
    with make_client(tmp_path) as c:
        gen(c, prompt="ship from Pune to Delhi")
        assert gen(c, prompt="ship from Delhi to Pune").json()["path"] == "cloud"


def test_a_lower_schema_threshold_turns_on_semantic_hits(tmp_path):
    with make_client(tmp_path) as c:
        gen(c, prompt="ship from Pune to Delhi")
        with sqlite3.connect(tmp_path / "t.db") as db:
            db.execute("UPDATE schemas SET threshold = 0.9")
        hit = gen(c, prompt="ship from Delhi to Pune").json()
    assert hit["path"] == "cache" and hit["similarity"] == 1.0


async def test_exact_mode_lookup_does_not_embed_the_prompt(tmp_path):
    # Embedding costs 10-30 ms on CPU; the spec wants cache lookups under 10 ms at p99.

    class CountingEmbedder(HashEmbedder):
        calls = 0

        def encode(self, text):
            self.calls += 1
            return super().encode(text)

    embedder = CountingEmbedder()
    db = await connect(tmp_path / "c.db")
    cache = SemanticCache(db, embedder, tmp_path / "index", 1.0, 24)
    await cache.store("h", "{}", "the prompt", {"a": 1}, None)
    hit, vec = await cache.lookup("h", "the prompt", "{}")
    await cache.load()
    await db.close()
    assert hit is not None and hit.output == {"a": 1} and vec is None
    assert embedder.calls == 0  # so the embedding model (350 MB) is never loaded


def test_the_embedding_model_is_loaded_by_its_first_use_only(monkeypatch):
    from gateway.config import Settings
    from gateway.embedding import make_embedder

    loaded = []

    class Model:
        def __init__(self, name, device):
            loaded.append(name)

        def encode(self, text, normalize_embeddings):
            return [1.0, 0.0]

    monkeypatch.setitem(
        sys.modules, "sentence_transformers", SimpleNamespace(SentenceTransformer=Model)
    )
    embedder = make_embedder(Settings(_env_file=None, embed_model="some-model"))
    assert loaded == []
    assert embedder.encode("a").tolist() == [1.0, 0.0] and embedder.dim == 2
    assert loaded == ["some-model"]


def test_semantic_hits_include_entries_stored_after_the_index_was_built(tmp_path):
    with make_client(tmp_path, cache_default_threshold=0.9) as c:
        gen(c, prompt="ship from Pune to Delhi")
        assert gen(c, prompt="ship from Delhi to Pune").json()["path"] == "cache"
        gen(c, prompt="a blue shirt in size M", force_path="cloud")  # stored with no lookup before
        assert gen(c, prompt="in size M a blue shirt").json()["path"] == "cache"


async def test_an_entry_stored_while_the_index_is_built_is_in_the_index(tmp_path):
    building = threading.Event()

    class SlowEmbedder(HashEmbedder):
        def encode(self, text):
            if text == "old":
                building.set()
                time.sleep(0.1)  # as the load of the real model
            return super().encode(text)

    db = await connect(tmp_path / "c.db")
    cache = SemanticCache(db, SlowEmbedder(), tmp_path / "index", 0.9, 24)
    await cache.store("h", "{}", "old", {"a": 1}, None)
    build = asyncio.create_task(cache.lookup("h", "other words", "{}"))
    await asyncio.to_thread(building.wait, 5)
    await cache.store("h", "{}", "a blue shirt", {"a": 2}, None)
    await build
    hit, _ = await cache.lookup("h", "shirt blue a", "{}")
    await db.close()
    assert hit is not None and hit.output == {"a": 2}


@pytest.mark.parametrize("threshold", [1.0, 0.9])
def test_expired_entries_are_deleted(tmp_path, threshold):
    """They hold the user's words, and only the same prompt deleted them."""
    with make_client(tmp_path, cache_default_threshold=threshold) as c:
        gen(c, prompt="old one")
        gen(c, prompt="old two")
        with sqlite3.connect(tmp_path / "t.db") as db:
            db.execute("UPDATE cache_entries SET expires_at = '2020-01-01'")
        gen(c, prompt="new")
        assert [e["prompt"] for e in c.get("/v1/cache").json()[0]["entries"]] == ["new"]
        assert all(len(i.ids) == 1 for i in c.app.state.cache.indexes.values())
        with sqlite3.connect(tmp_path / "t.db") as db:
            db.execute("UPDATE cache_entries SET expires_at = '2020-01-01'")
    with make_client(tmp_path) as c:  # also at the start
        assert c.get("/v1/cache").json() == []

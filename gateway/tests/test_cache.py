import sqlite3

from gateway.tests.test_gateway import ORDER, PROMPT, make_client

SENTIMENT = {"type": "object", "properties": {"label": {"enum": ["pos", "neg"]}},
             "required": ["label"]}  # fmt: skip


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


def test_no_cross_schema_hits(tmp_path):
    with make_client(tmp_path) as c:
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
    with make_client(tmp_path) as c:
        gen(c)
    assert list((tmp_path / "faiss").glob("*.index"))
    with make_client(tmp_path) as c:
        assert gen(c).json()["path"] == "cache"
    for f in (tmp_path / "faiss").glob("*.index"):
        f.unlink()
    with make_client(tmp_path) as c:
        assert gen(c).json()["path"] == "cache"


def test_cache_endpoints_list_delete_and_clear(tmp_path):
    with make_client(tmp_path) as c:
        gen(c)
        gen(c, prompt="Classify: great product", schema=SENTIMENT)
        gen(c, prompt="Classify: bad product", schema=SENTIMENT)
        groups = {g["schema"]["required"][0]: g for g in c.get("/v1/cache").json()}
        assert len(groups["label"]["entries"]) == 2 and groups["item"]["threshold"] == 0.98
        entry = groups["item"]["entries"][0]
        assert c.delete(f"/v1/cache/{entry['id']}").status_code == 204
        assert c.delete(f"/v1/cache/{entry['id']}").status_code == 404
        assert gen(c).json()["path"] == "cloud"
        assert c.delete("/v1/cache").json() == {"deleted": 3}
        assert c.get("/v1/cache").json() == []

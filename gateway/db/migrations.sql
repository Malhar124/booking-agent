CREATE TABLE IF NOT EXISTS schemas (
  schema_hash   TEXT PRIMARY KEY,
  schema_json   TEXT NOT NULL,
  threshold     REAL NOT NULL DEFAULT 1.0,
  created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cache_entries (
  id              INTEGER PRIMARY KEY,
  schema_hash     TEXT NOT NULL REFERENCES schemas(schema_hash),
  prompt          TEXT NOT NULL,
  prompt_hash     TEXT NOT NULL,
  output_json     TEXT NOT NULL,
  faiss_id        INTEGER NOT NULL,
  hits            INTEGER NOT NULL DEFAULT 0,
  last_similarity REAL,
  created_at      TEXT NOT NULL,
  expires_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cache_schema ON cache_entries(schema_hash);
CREATE INDEX IF NOT EXISTS idx_cache_prompt ON cache_entries(schema_hash, prompt_hash);

CREATE TABLE IF NOT EXISTS requests (
  id              INTEGER PRIMARY KEY,
  ts              TEXT NOT NULL,
  schema_hash     TEXT NOT NULL,
  prompt_hash     TEXT NOT NULL,
  path            TEXT NOT NULL CHECK (path IN ('cache','cloud','local')),
  valid           INTEGER NOT NULL,
  fallback_reason TEXT,
  similarity      REAL,
  latency_ms      REAL NOT NULL,
  ttft_ms         REAL,
  tokens          INTEGER,
  cost_usd        REAL,
  error           TEXT
);
CREATE INDEX IF NOT EXISTS idx_requests_ts ON requests(ts);
